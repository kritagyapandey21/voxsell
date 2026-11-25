"""Deterministic stand-in for the LLM (LLM_PROVIDER=mock, or no API key).

It implements the same `complete()` contract with keyword rules instead of a
model. The point is NOT to be smart: it lets CI and the scripted personas
exercise the whole agent loop (tool calls, the state machine, guardrails, DB writes)
for free and without flaky results. Real conversations use a real LLM.

Per call it: (1) plans tool calls from the user's words, (2) issues the next
one not yet executed this turn, (3) once all have run, writes a templated
reply from the tool results.
"""
import json
import re
import uuid
from collections import Counter

from app.agent.llm import LLMResult, ToolCall

QUESTION = re.compile(r"price|pricing|cost|kitna|\bplan\b|discount|tally|migrat|gst|\bsap\b|\bsoc\b|integrat|secur|trial|refund", re.I)
BOOK = re.compile(r"\bdemo\b|\bbook\b|schedule|meeting", re.I)
PICK = re.compile(r"\bfirst\b|\b1st\b|pehla|works for me|that works|sounds good|\bhaan\b|\byes\b", re.I)
END = re.compile(r"\bbye\b|goodbye|that's all|dhanyavaad|shukriya", re.I)
PRICE_OBJECTION = re.compile(r"expensive|too much|costly|mehenga", re.I)
EMAIL = re.compile(r"\be-?mail\b", re.I)
NEED = re.compile(r"mess|manual|spreadsheet|excel|problem|challenge|struggl|errors|dikkat|pareshani", re.I)
DECISION_MAKER = re.compile(r"i'?m the (founder|owner|ceo|cfo|md|director)|i (make|take) the (call|decision)|i sign off|owner hoon", re.I)
INFLUENCER = re.compile(r"(ask|check with) my|approval|my (boss|cfo|md|manager)", re.I)
MONEY = re.compile(r"(?:₹|rs\.?)\s?(\d[\d,]*)", re.I)
TIMELINE = re.compile(r"(\d+|one|two|three|four|six) (day|week|month)s?|next quarter|this month|asap", re.I)
ACRONYM = re.compile(r"\b[A-Z][A-Z0-9]+\b")
WORDS = re.compile(r"[a-z]{3,}")

NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "six": 6}
UNIT_DAYS = {"day": 1, "week": 7, "month": 30}

TEXT = {
    "en": {
        "answer": "Good question. {snippet}", "price_ack": "I hear you on cost. ",
        "unknown": "I don't have confirmed information on that, so I'll have a specialist follow up with you by email.",
        "email": "Sure, I'll email you the details today. Would a quick 30-minute demo also help?",
        "offer": "I can do {first} or {second}. Which works better?", "offer_one": "I can do {first}. Does that work?",
        "booked": "Done! You're booked for {time}. The invite is on its way to your email.",
        "taken": "Sorry, that slot was just taken. I can do {first} instead.", "bye": "Thanks for your time. Have a great day!",
        "ask_need": "How are you handling invoicing and accounts today, and what's the biggest headache?",
        "ask_authority": "Who else would be involved in choosing a tool like this?",
        "ask_timeline": "When would you ideally like a new system running?",
        "ask_budget": "Do you have a rough monthly budget in mind?",
        "ask_demo": "Sounds like a good fit. Shall I book you a quick 30-minute demo?",
        "anything_else": "Is there anything else I can help with?",
    },
    "hinglish": {
        "answer": "Ji bilkul. Hamare documents ke hisaab se: {snippet}", "price_ack": "Ji, budget ki baat main samajh sakti hoon. ",
        "unknown": "Is baare mein mere paas confirmed jaankari nahi hai, toh hamare specialist aapko email par follow up karenge.",
        "email": "Ji zaroor, main aaj hi details email kar deti hoon. Kya ek chhota 30-minute demo bhi book kar doon?",
        "offer": "Mere paas {first} ya {second} ka slot hai. Aapke liye kaunsa theek rahega?",
        "offer_one": "Mere paas {first} ka slot hai. Kya yeh theek hai?",
        "booked": "Ho gaya! Aapka demo {time} ke liye book hai. Invite email par aa jayega.",
        "taken": "Sorry, woh slot abhi book ho gaya. Kya {first} chalega?", "bye": "Aapka bahut shukriya, aapka din accha ho!",
        "ask_need": "Abhi aap invoicing aur accounts kaise manage karte hain, aur sabse badi dikkat kya hai?",
        "ask_authority": "Aisa tool choose karne mein aur kaun kaun involved hoga?",
        "ask_timeline": "Aap naya system kab tak start karna chahte hain?",
        "ask_budget": "Kya aapke mann mein koi monthly budget hai?",
        "ask_demo": "Lagta hai CloudBooks aapke liye sahi rahega. Kya main ek 30-minute demo book kar doon?",
        "anything_else": "Aur kuch help kar sakti hoon?",
    },
}


class MockLLM:
    name = "mock"

    async def complete(self, messages: list[dict], tools: list[dict]) -> LLMResult:
        system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
        lang = "hinglish" if re.search(r"Reply in (Hinglish|Hindi)", system) else "en"
        last_user = max(i for i, m in enumerate(messages) if m["role"] == "user")
        user_text = messages[last_user]["content"]
        history, this_turn = _tool_results(messages[:last_user]), _tool_results(messages[last_user + 1:])

        offered = next((r["slots"] for n, _, r in reversed(history) if n == "check_availability" and r.get("slots")), [])
        booked = any(n == "book_demo" and r.get("booked") for n, _, r in history)

        remaining = Counter(name for name, _, _ in this_turn)
        for name, args in _plan(user_text, offered, booked):
            if remaining[name]:
                remaining[name] -= 1
            else:
                return _call(name, args)

        search = next((r for n, _, r in this_turn if n == "search_knowledge_base"), None)
        if search and _unanswered(user_text, search) and "create_follow_up_task" not in [n for n, _, _ in this_turn]:
            return _call("create_follow_up_task", {"kind": "specialist_question", "note": user_text})
        return LLMResult(content=_compose(this_turn, TEXT[lang], system))


def _call(name: str, args: dict) -> LLMResult:
    return LLMResult(content=None, tool_calls=[ToolCall(f"call_{uuid.uuid4().hex[:8]}", name, json.dumps(args))])


def _tool_results(messages: list[dict]) -> list[tuple[str, dict, dict]]:
    """[(tool name, args, result)] in order, pairing assistant tool_calls with tool messages."""
    calls, out = {}, []
    for m in messages:
        for c in m.get("tool_calls") or []:
            calls[c["id"]] = (c["function"]["name"], json.loads(c["function"]["arguments"] or "{}"))
        if m["role"] == "tool" and m.get("tool_call_id") in calls:
            name, args = calls[m["tool_call_id"]]
            out.append((name, args, json.loads(m["content"])))
    return out


def _plan(text: str, offered: list[dict], booked: bool) -> list[tuple[str, dict]]:
    plan = []
    if bant := _extract_bant(text):
        plan.append(("update_qualification", bant))
    if PRICE_OBJECTION.search(text):
        plan.append(("log_objection", {"kind": "price", "detail": text}))
    if EMAIL.search(text):
        plan.append(("log_objection", {"kind": "send_email", "detail": text}))
        plan.append(("create_follow_up_task", {"kind": "follow_up_email", "note": text}))
    if QUESTION.search(text):
        plan.append(("search_knowledge_base", {"query": _question(text)}))
    if offered and not booked and PICK.search(text):
        plan.append(("book_demo", {"slot_id": offered[0]["slot_id"]}))
    elif BOOK.search(text) and not booked:
        plan.append(("check_availability", {}))
    if END.search(text):
        plan.append(("end_call", {"reason": "completed"}))
    return plan


def _extract_bant(text: str) -> dict:
    bant: dict = {}
    if NEED.search(text):
        bant["need"] = text
    if DECISION_MAKER.search(text):
        bant["authority"] = "decision_maker"
    elif INFLUENCER.search(text):
        bant["authority"] = "influencer"
    if money := MONEY.search(text):
        bant["budget"], bant["budget_inr_per_month"] = text, int(money.group(1).replace(",", ""))
    if timeline := TIMELINE.search(text):
        phrase = timeline.group(0).lower()
        bant["timeline"] = phrase
        if timeline.group(2):
            count = NUMBERS.get(timeline.group(1).lower()) or int(timeline.group(1))
            bant["timeline_days"] = count * UNIT_DAYS[timeline.group(2).lower()]
        else:
            bant["timeline_days"] = {"next quarter": 90, "this month": 30, "asap": 7}[phrase]
    return bant


def _question(text: str) -> str:
    sentences = re.split(r"(?<=[.!?])\s+", text)
    return next((s for s in reversed(sentences) if "?" in s), None) or next(s for s in sentences if QUESTION.search(s))


def _unanswered(question: str, search: dict) -> bool:
    """Treat as unanswered if nothing was found, or an acronym asked about (SAP, SOC) isn't in any result."""
    texts = " ".join(r["text"] for r in search.get("results", []))
    return not search.get("found") or any(a not in texts for a in ACRONYM.findall(question))


def _best_snippet(question: str, results: list[dict]) -> str:
    """Pick the result sharing the most words with the question (heading counts double)."""
    q = {w[:5] for w in WORDS.findall(question.lower())}

    asks_price = bool(re.search(r"price|cost|kitna", question, re.I))

    def overlap(r: dict) -> int:
        heading, _, body = r["text"].partition("\n")
        score = 2 * len(q & {w[:5] for w in WORDS.findall(heading.lower())}) + len(q & {w[:5] for w in WORDS.findall(body.lower())})
        return score + (3 if asks_price and "₹" in heading else 0)  # price question -> prefer the chunk with a price

    heading, _, body = max(results, key=overlap)["text"].partition("\n")
    body = " ".join(line.strip("- ").strip() for line in body.splitlines() if line.strip())
    snippet = f"{heading.split(' > ')[-1]}: {body}"
    return snippet if len(snippet) <= 220 else snippet[:220].rsplit(" ", 1)[0] + "..."


def _compose(turn: list[tuple[str, dict, dict]], t: dict, system: str) -> str:
    done = {name: (args, result) for name, args, result in turn}
    if "book_demo" in done:
        result = done["book_demo"][1]
        return t["booked"].format(time=result["time"]) if result.get("booked") else t["taken"].format(
            first=result["alternatives"][0]["time"] if result.get("alternatives") else "another time")
    if "check_availability" in done:
        slots = done["check_availability"][1].get("slots", [])
        if len(slots) >= 2:
            return t["offer"].format(first=slots[0]["time"], second=slots[1]["time"])
        return t["offer_one"].format(first=slots[0]["time"]) if slots else t["anything_else"]

    reply = t["price_ack"] if any(n == "log_objection" and a.get("kind") == "price" for n, a, _ in turn) else ""
    if "create_follow_up_task" in done:
        reply += t["email"] if done["create_follow_up_task"][0].get("kind") == "follow_up_email" else t["unknown"]
    elif "search_knowledge_base" in done:
        args, result = done["search_knowledge_base"]
        reply += t["answer"].format(snippet=_best_snippet(args["query"], result["results"]))
    elif "end_call" not in done:
        reply += _next_question(turn, t, system)
    if "end_call" in done:
        reply = f"{reply} {t['bye']}".strip()
    return reply


def _next_question(turn: list, t: dict, system: str) -> str:
    update = next((r for n, _, r in reversed(turn) if n == "update_qualification"), None)
    if update is not None:
        unknown = update.get("still_unknown", [])
    else:
        match = re.search(r"Still unknown: ([^\n.]*)", system)
        unknown = [u.strip() for u in match.group(1).split(",")] if match and match.group(1) != "nothing" else []
    if "Demo booked: yes" in system:
        return t["anything_else"]
    return t[f"ask_{unknown[0]}"] if unknown else t["ask_demo"]
