from datetime import date, timedelta
from zoneinfo import ZoneInfo

from app.models import LeadStage
from scripts.seed_data import DEALS, LEADS, PREBOOKED_LEAD_EMAIL, PRIOR_NOTES, generate_slots


def test_slots_only_in_business_hours():
    zone = ZoneInfo("Asia/Kolkata")
    slots = generate_slots(date(2026, 11, 25))
    assert slots
    for _, start, end in slots:
        local = start.astimezone(zone)
        assert start.tzinfo is not None
        assert local.weekday() < 5
        assert 10 <= local.hour < 17 and local.hour != 13
        assert end - start == timedelta(minutes=30)


def test_slots_are_deterministic():
    assert generate_slots(date(2026, 11, 25)) == generate_slots(date(2026, 11, 25))


def test_twenty_leads_with_unique_emails_and_valid_stages():
    assert len(LEADS) == 20
    assert len({lead["email"] for lead in LEADS}) == 20
    assert all(lead["stage"] in set(LeadStage) for lead in LEADS)


def test_notes_and_deals_reference_real_leads():
    emails = {lead["email"] for lead in LEADS}
    assert set(PRIOR_NOTES) <= emails
    assert set(DEALS) <= emails
    assert PREBOOKED_LEAD_EMAIL in emails
