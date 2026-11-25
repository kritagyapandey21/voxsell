"""Static demo data for the fictional "CloudBooks" tenant.

Pure data plus one pure function (`generate_slots`), so it's unit-testable
without a database. All people, emails (.example TLD, RFC 2606) and phone
numbers are fictional.
"""
import random
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

TENANT = {
    "name": "CloudBooks",
    "slug": "cloudbooks",
    "timezone": "Asia/Kolkata",
    "profile": {
        "company_name": "CloudBooks",
        "product_summary": "Cloud accounting and GST-compliant invoicing for Indian SMBs.",
        "agent_name": "Aria",
        "currency": "INR",
        "demo_minutes": 30,
    },
}

ADMIN = {"email": "admin@cloudbooks.example", "full_name": "Demo Admin", "password": "demo1234"}

SALES_REPS = ("Rhea Desai", "Kabir Sethi")

# (first, last, company, title, size, industry, source, stage, language)
_LEAD_ROWS = [
    ("Priya", "Sharma", "Sharma Textiles", "Finance Manager", 45, "Manufacturing", "web_form", "new", "en"),
    ("Rohan", "Verma", "Verma & Sons Traders", "Owner", 12, "Retail", "web_form", "new", "hinglish"),
    ("Ananya", "Iyer", "BrightPath Edtech", "CFO", 120, "Education", "web_form", "new", "en"),
    ("Vikram", "Singh", "Singh Logistics", "Director", 80, "Logistics", "inbound_call", "contacted", "hi"),
    ("Sarah", "Thompson", "Northwind Design Studio", "Operations Lead", 25, "Services", "web_form", "new", "en"),
    ("Arjun", "Nair", "Kerala Spice Exports", "Accounts Head", 60, "Export", "csv_import", "contacted", "en"),
    ("Meera", "Kapoor", "Kapoor Clinics", "Practice Manager", 35, "Healthcare", "web_form", "qualified", "hinglish"),
    ("Karan", "Malhotra", "UrbanCart", "Co-founder", 18, "E-commerce", "web_form", "new", "hinglish"),
    ("Fatima", "Shaikh", "Crescent Pharma Distributors", "Finance Controller", 150, "Pharma", "referral", "qualified", "en"),
    ("Deepak", "Joshi", "Joshi Builders", "Owner", 40, "Construction", "inbound_call", "nurture", "hi"),
    ("Emily", "Chen", "Lotus Interiors", "Founder", 8, "Services", "web_form", "new", "en"),
    ("Suresh", "Reddy", "Deccan Auto Parts", "CFO", 220, "Manufacturing", "csv_import", "demo_booked", "en"),
    ("Neha", "Gupta", "Gupta CA Associates", "Partner", 15, "Accounting", "referral", "contacted", "hinglish"),
    ("Aditya", "Rao", "PixelForge Studios", "COO", 55, "Media", "web_form", "new", "en"),
    ("Lakshmi", "Menon", "Menon Hospitality", "GM Finance", 90, "Hospitality", "web_form", "unqualified", "en"),
    ("Imran", "Khan", "Khan Leather Works", "Owner", 30, "Manufacturing", "inbound_call", "new", "hi"),
    ("Olivia", "Martins", "GreenLeaf Organics", "Finance Lead", 22, "FMCG", "web_form", "won", "en"),
    ("Rahul", "Bansal", "Bansal Electronics", "Director", 65, "Retail", "web_form", "lost", "hinglish"),
    ("Kavya", "Pillai", "Nimbus SaaS Labs", "Head of Finance", 40, "Software", "web_form", "new", "en"),
    ("Manoj", "Tiwari", "Tiwari Agro Industries", "Accountant", 70, "Agriculture", "csv_import", "contacted", "hi"),
]


def _email(first: str, last: str, company: str) -> str:
    domain = "".join(ch for ch in company.lower() if ch.isalnum())
    return f"{first.lower()}.{last.lower()}@{domain}.example"


LEADS = [
    {
        "first_name": first, "last_name": last, "company": company, "job_title": title,
        "company_size": size, "industry": industry, "source": source, "stage": stage,
        "language": language, "email": _email(first, last, company), "phone": f"+91 90000 {i:05d}",
    }
    for i, (first, last, company, title, size, industry, source, stage, language) in enumerate(_LEAD_ROWS, 1)
]

# Prior-call notes: the agent loads these at call start (long-term memory).
PRIOR_NOTES = {
    "vikram.singh@singhlogistics.example": "Prior call (Hindi): currently on Tally, worried about data migration. "
    "Asked to call back after quarter-end GST filing.",
    "arjun.nair@keralaspiceexports.example": "Interested in multi-currency invoicing for exports. "
    "Budget approval needed from the MD.",
    "neha.gupta@guptacaassociates.example": "CA firm managing ~40 client books; asked whether there is an accountant/partner plan.",
    "deepak.joshi@joshibuilders.example": "Said timing is not right; revisit in about 3 months. Prefers Hindi.",
    "manoj.tiwari@tiwariagroindustries.example": "Needs owner approval; asked for pricing in writing.",
}

# Pre-existing deals so the pipeline and analytics aren't empty. Amount = annual price.
DEALS = {
    "meera.kapoor@kapoorclinics.example": ("Kapoor Clinics - Growth", "Growth", 29990, "open"),
    "fatima.shaikh@crescentpharmadistributors.example": ("Crescent Pharma - Business", "Business", 79990, "open"),
    "suresh.reddy@deccanautoparts.example": ("Deccan Auto Parts - Business", "Business", 79990, "open"),
    "olivia.martins@greenleaforganics.example": ("GreenLeaf - Growth", "Growth", 29990, "won"),
    "rahul.bansal@bansalelectronics.example": ("Bansal Electronics - Growth", "Growth", 29990, "lost"),
}

# The demo_booked lead already holds the first available slot.
PREBOOKED_LEAD_EMAIL = "suresh.reddy@deccanautoparts.example"


def generate_slots(
    start: date, days: int = 14, tz: str = "Asia/Kolkata", reps: tuple[str, ...] = SALES_REPS
) -> list[tuple[str, datetime, datetime]]:
    """30-minute demo slots, weekdays 10:00-17:00 local, lunch 13:00-14:00 blocked.

    About 30% of slots are randomly dropped (seeded, so deterministic) so availability
    looks realistic. Returns (rep_name, start_utc, end_utc) tuples.
    """
    zone = ZoneInfo(tz)
    rng = random.Random(42)
    slots = []
    for offset in range(1, days + 1):  # start tomorrow
        day = start + timedelta(days=offset)
        if day.weekday() >= 5:
            continue
        for hour in range(10, 17):
            if hour == 13:
                continue
            for minute in (0, 30):
                local_start = datetime.combine(day, time(hour, minute), tzinfo=zone)
                for rep in reps:
                    if rng.random() < 0.3:
                        continue
                    start_utc = local_start.astimezone(timezone.utc)
                    slots.append((rep, start_utc, start_utc + timedelta(minutes=30)))
    return slots
