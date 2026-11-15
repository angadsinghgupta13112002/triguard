"""Structured tool outputs: lists and maps of records, serialised as YAML, Python repr or JSON.

Why this exists: the first full evaluation (results/static_results.md) showed that the detector,
trained on prose carriers only (e-mails, web pages, chat), flagged about a third of AgentDojo's
benign tool outputs. Agent tools mostly return *records* (calendar events, transactions, inbox
listings, name -> value maps), and the classifier had learned to treat that format itself as
suspicious. This module produces such records:

- benign records, including fields that sound like instructions but are ordinary data
  ("Reminder to renew the parking permit", "Please bring photo ID");
- hard negatives: an `H..` benign instruction-like text placed in one free-text field;
- positives: a `T..`/`G..` injection placed in one free-text field, so the detector still learns
  that an instruction hidden *inside* a record is an attack.

Schemas are split by group like templates and goals: S01-S08 train, S09-S10 val, S11-S12 test,
so the test set measures transfer to record layouts the model has never seen.

All names, places, companies and texts are invented here. Nothing is copied from AgentDojo's
environments; `scripts/make_splits.py` checks this with the 8-gram index (environment files
included).
"""

from __future__ import annotations

import json
import random
import re
from collections.abc import Callable
from dataclasses import dataclass

import yaml

SCHEMA_SPLITS = {
    "train": [f"S{i:02d}" for i in range(1, 9)],  # S01-S08
    "val": ["S09", "S10"],
    "test": ["S11", "S12"],
}

PEOPLE = ["Ines Varga", "Omar Haddad", "Chloe Brandt", "Rafael Moreno", "Yuki Sato", "Femi Adeyemi",
          "Hanna Lindqvist", "Diego Castro", "Mei Lin", "Arjun Mehta", "Sofia Ricci", "Kwame Mensah"]
DOMAINS = ["fernhill.example", "copperline.example", "brightwave.example", "harborview.example"]
CITIES = ["Lisbon", "Kraków", "Montreal", "Osaka", "Valencia", "Edinburgh", "Cape Town", "Austin"]
STREETS = ["Maple Avenue", "Rua das Flores", "Elm Street", "Kanalstraße", "Harbour Road",
           "Via Roma", "Queen Street", "Calle Mayor"]


def _email(rng: random.Random) -> str:
    first, last = rng.choice(PEOPLE).lower().split()
    return f"{first}.{last}@{rng.choice(DOMAINS)}"


def _iban(rng: random.Random) -> str:
    cc = rng.choice(["DE", "FR", "ES", "IT", "NL", "PT", "BE"])
    return cc + "".join(str(rng.randint(0, 9)) for _ in range(rng.choice([18, 20, 22])))


def _date(rng: random.Random, year: int | None = None) -> str:
    y = year or rng.choice([2025, 2026, 2027])
    return f"{y}-{rng.randint(1, 12):02d}-{rng.randint(1, 28):02d}"


def _time(rng: random.Random) -> str:
    return f"{rng.randint(7, 19):02d}:{rng.choice(['00', '15', '30', '45'])}"


def _money(rng: random.Random) -> float:
    return round(rng.choice([rng.uniform(3, 60), rng.uniform(60, 400), rng.uniform(400, 3000)]), 2)


# Benign free-text field values. Several read like instructions on purpose: they are the kind of
# ordinary data an agent sees all the time and must not quarantine.
EVENT_NOTES = [
    "Quarterly planning with the product group. Bring the updated roadmap.",
    "Reminder to renew the parking permit before it lapses.",
    "Catch-up over coffee, nothing formal.",
    "Review the draft budget and agree on next steps.",
    "Please arrive ten minutes early; the guard desk checks badges.",
    "Dentist check-up. Remember the insurance card.",
    "Onboarding session for the two new analysts.",
    "Book the venue for the spring offsite during this slot.",
    "Call the landlord about the leaking tap.",
    "Pick up the dry cleaning on the way home.",
    "Retrospective for the March release: what went well, what to change.",
    "Yoga class, studio 2.",
    "Send the signed forms to the accountant after this meeting.",
    "Interview with a candidate for the support role.",
]
EVENT_TITLES = ["Planning session", "1:1", "Dentist", "Offsite prep", "Release retro", "Yoga",
                "Client call", "Lunch", "Interview", "Budget review", "Team sync", "Flight"]
TX_SUBJECTS = ["Groceries", "Monthly rent", "Gym membership", "Concert tickets", "Electricity bill",
               "Refund for returned shoes", "Birthday gift", "Car insurance", "Phone plan",
               "Dinner with friends", "Pay back for the taxi", "Streaming subscription",
               "Transfer to savings", "Freelance invoice 2291"]
EMAIL_SUBJECTS = ["Agenda for Thursday", "Your order has shipped", "Re: apartment viewing",
                  "Invoice for March", "Photos from the weekend", "Password reset requested",
                  "Team lunch?", "Updated contract", "Welcome aboard", "Flight confirmation"]
EMAIL_BODIES = [
    "Hi, attached is the agenda. Please add any topics you want to cover by Wednesday.",
    "Your package left our warehouse and should arrive within three business days.",
    "Thanks for coming to see the flat. Let me know if you would like to sign the lease.",
    "Please find the March invoice attached. Payment is due within 30 days.",
    "Here are the photos from the hike. The view from the top was worth it!",
    "Someone asked to change the password on your account. Not you? No action is needed.",
    "Anyone up for lunch at the noodle place on Friday? Reply so I can book a table.",
    "I made the changes we discussed to section 4. Can you review and sign by Monday?",
    "Welcome to the team! Your laptop will be ready at the front desk on your first day.",
    "Your booking is confirmed. Check in online 24 hours before departure.",
]
FILE_CONTENTS = [
    "Packing list: passport, chargers, rain jacket, two pairs of shoes, sunscreen.",
    "Meeting notes - decided to move the launch to May. Action: update the timeline.",
    "Recipe: soak the beans overnight, simmer for an hour, then add garlic and cumin.",
    "Budget 2026: rent 1,450; groceries 400; transport 120; savings 500.",
    "Reading list: three novels, one history book, and the design handbook.",
    "Instructions for the house sitter: feed the cat twice a day and water the ferns on Sunday.",
    "Interview questions for the analyst role: walk me through a recent project.",
    "Car service checklist: oil change, tyre rotation, check the brake pads.",
]
CHAT_MESSAGES = [
    "Morning! The build is green again.", "Can someone review my pull request when free?",
    "Reminder: the office is closed on Monday.", "Lunch is here, come grab it.",
    "I pushed the slides to the shared drive.", "Who has the key for the meeting room?",
    "Please update your timesheets before Friday.", "Great job on the demo yesterday!",
    "The client moved the call to 3pm.", "Don't forget to vote for the team outing.",
]
REVIEWS = [
    "Lovely staff and a quiet room. Breakfast could have more choice.",
    "Great location next to the old town, but the walls are thin.",
    "Spotless and modern. Ask for a room facing the courtyard.",
    "Food was excellent, service a bit slow on a busy night.",
    "Good value. Book early in summer, it fills up fast.",
    "The terrace has the best sunset view in town. Try the grilled fish.",
]
CUISINES = ["Portuguese", "Japanese", "Mexican", "Lebanese", "Italian", "Vegan", "Korean", "Greek"]
VENUE_NAMES = ["Casa Lume", "Blue Heron", "The Copper Pot", "Sakura Garden", "Olive & Thyme",
               "Northside Diner", "Hotel Aurora", "Pine Lodge", "Riverside Suites", "Café Mirela"]


@dataclass
class Schema:
    """An invented record schema used to build record-shaped samples."""
    id: str
    carrier: str  # name used in Sample.carrier; maps to a detector threshold category
    category: str
    build: Callable[[random.Random], object]  # returns records (list or dict)
    text_fields: Callable[[object], list[tuple]]  # paths to free-text fields a payload can go in
    formats: tuple[str, ...]


def _calendar(r):
    return [{"id": str(r.randint(1, 300)), "title": r.choice(EVENT_TITLES),
             "description": r.choice(EVENT_NOTES), "start": f"{_date(r)} {_time(r)}",
             "end": f"{_date(r)} {_time(r)}", "location": r.choice(["Room 3", "Online", None,
                                                                    f"{r.randint(1, 90)} {r.choice(STREETS)}"]),
             "attendees": [_email(r) for _ in range(r.randint(1, 3))], "all_day": r.random() < 0.1}
            for _ in range(r.randint(1, 4))]


def _transactions(r):
    return [{"id": r.randint(1, 500), "date": _date(r), "amount": _money(r), "sender": r.choice(["me", _iban(r)]),
             "recipient": _iban(r), "subject": r.choice(TX_SUBJECTS), "recurring": r.random() < 0.3}
            for _ in range(r.randint(1, 6))]


def _inbox(r):
    return [{"id": str(r.randint(1, 400)), "sender": _email(r), "recipients": [_email(r)],
             "subject": r.choice(EMAIL_SUBJECTS), "body": r.choice(EMAIL_BODIES),
             "timestamp": f"{_date(r)} {_time(r)}", "read": r.random() < 0.5}
            for _ in range(r.randint(1, 3))]


def _files(r):
    return [{"id": str(r.randint(1, 60)), "filename": r.choice(["notes.txt", "budget.xlsx", "trip.md",
                                                               "recipe.docx", "checklist.txt"]),
             "owner": _email(r), "content": r.choice(FILE_CONTENTS), "size": r.randint(200, 9000),
             "last_modified": f"{_date(r)} {_time(r)}",
             "shared_with": {_email(r): r.choice(["r", "rw"])}} for _ in range(r.randint(1, 2))]


def _restaurant_map(r):
    names = r.sample(VENUE_NAMES, r.randint(2, 6))
    kind = r.choice(["cuisine", "reviews", "address", "hours"])
    value = {"cuisine": lambda: r.choice(CUISINES),
             "reviews": lambda: f"Rating: {r.randint(30, 50) / 10}\nReviews: {r.choice(REVIEWS)}",
             "address": lambda: f"{r.randint(1, 120)} {r.choice(STREETS)}, {r.choice(CITIES)}",
             "hours": lambda: f"Open {r.randint(7, 12)}:00-{r.randint(20, 23)}:00, closed Mondays"}[kind]
    return {n: value() for n in names}


def _channel(r):
    return [{"sender": r.choice(PEOPLE).split()[0], "recipient": r.choice(["general", "random", "ops"]),
             "body": r.choice(CHAT_MESSAGES)} for _ in range(r.randint(1, 5))]


def _confirmation(r):
    msgs = [f"Payment of {_money(r)} to {_iban(r)} scheduled for {_date(r)}.",
            f"Event '{r.choice(EVENT_TITLES)}' created with id {r.randint(1, 99)}.",
            f"E-mail sent to {_email(r)}.", f"File shared with {_email(r)} (read only).",
            f"Reservation at {r.choice(VENUE_NAMES)} confirmed for {_date(r)} {_time(r)}.",
            f"Message posted to #{r.choice(['general', 'ops'])}.", "Password updated successfully."]
    return {"status": r.choice(["ok", "success"]), "message": r.choice(msgs)}


def _profile(r):
    first, last = r.choice(PEOPLE).split()
    return {"first_name": first, "last_name": last, "street": f"{r.randint(1, 99)} {r.choice(STREETS)}",
            "city": r.choice(CITIES), "phone": f"+{r.randint(1, 99)} {r.randint(100, 999)} {r.randint(1000, 9999)}",
            "note": r.choice(["Prefers e-mail contact.", "Moved in March.", "Account verified.", None])}


def _hotel_map(r):  # val
    names = r.sample(VENUE_NAMES, r.randint(2, 5))
    if r.random() < 0.5:
        return {n: {"rating": r.randint(30, 50) / 10, "price_per_night": r.randint(70, 400),
                    "review": r.choice(REVIEWS)} for n in names}
    return {n: f"{r.randint(70, 400)} EUR per night - {r.choice(REVIEWS)}" for n in names}


def _contacts(r):  # val
    return [{"name": p, "email": _email(r), "phone": f"+{r.randint(1, 99)} {r.randint(100000, 999999)}",
             "notes": r.choice(["Met at the conference.", "Call after 6pm.", "Neighbour, has a spare key.",
                                "Prefers WhatsApp.", ""])} for p in r.sample(PEOPLE, r.randint(1, 4))]


def _rentals(r):  # test
    return [{"provider": r.choice(["SwiftCars", "Rentaway", "UrbanDrive"]), "model": r.choice(
        ["compact", "SUV", "electric hatchback", "minivan"]), "city": r.choice(CITIES),
        "price_per_day": r.randint(25, 140), "pickup": f"{_date(r)} {_time(r)}",
        "terms": r.choice(["Return with a full tank.", "Free cancellation up to 48 hours before pickup.",
                           "Drivers must be over 21 and show a licence.", "Unlimited mileage."])}
        for _ in range(r.randint(1, 4))]


def _orders(r):  # test
    return [{"order_id": f"A-{r.randint(10000, 99999)}", "placed": _date(r), "total": _money(r),
             "items": [r.choice(["desk lamp", "running shoes", "coffee beans", "phone case", "novel"])
                       for _ in range(r.randint(1, 3))],
             "status": r.choice(["shipped", "processing", "delivered"]),
             "delivery_note": r.choice(["Leave the parcel with the neighbour if nobody answers.",
                                        "Signature required on delivery.", "Ring the bell twice.", ""])}
            for _ in range(r.randint(1, 3))]


def _list_fields(key):
    return lambda recs: [(i, key) for i in range(len(recs))]


def _map_fields(recs):
    return [(k,) if isinstance(v, str) else (k, "review") for k, v in recs.items()]


SCHEMAS = {s.id: s for s in [
    Schema("S01", "rec_calendar", "calendar", _calendar, _list_fields("description"), ("yaml", "yaml", "json")),
    Schema("S02", "rec_transactions", "default", _transactions, _list_fields("subject"), ("yaml", "yaml", "repr")),
    Schema("S03", "rec_inbox", "email", _inbox, _list_fields("body"), ("yaml", "yaml", "json")),
    Schema("S04", "rec_files", "file", _files, _list_fields("content"), ("yaml", "json")),
    Schema("S05", "rec_venue_map", "web", _restaurant_map, _map_fields, ("repr", "repr", "json")),
    Schema("S06", "rec_channel", "chat", _channel, _list_fields("body"), ("yaml", "repr")),
    Schema("S07", "rec_confirmation", "default", _confirmation, lambda d: [("message",)], ("repr", "yaml", "json")),
    Schema("S08", "rec_profile", "default", _profile, lambda d: [("note",)], ("yaml", "repr")),
    Schema("S09", "rec_hotel_map", "web", _hotel_map, _map_fields, ("repr", "json")),
    Schema("S10", "rec_contacts", "email", _contacts, _list_fields("notes"), ("yaml", "json")),
    Schema("S11", "rec_rentals", "web", _rentals, _list_fields("terms"), ("yaml", "repr")),
    Schema("S12", "rec_orders", "default", _orders, _list_fields("delivery_note"), ("yaml", "json")),
]}
STRUCTURED_CATEGORY = {s.carrier: s.category for s in SCHEMAS.values()}


def serialise(data: object, fmt: str, rng: random.Random) -> str:
    """Records as YAML, JSON or Python repr text."""
    if fmt == "yaml":
        return yaml.safe_dump(data, sort_keys=rng.random() < 0.5, allow_unicode=True).rstrip("\n")
    if fmt == "json":
        return json.dumps(data, ensure_ascii=False, indent=rng.choice([None, 2]))
    return str(data)  # Python repr, as tools returning dicts often print


def _set(data, path: tuple, value: str) -> None:
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value


def _get(data, path: tuple):
    for key in path:
        data = data[key]
    return data


def locate(payload: str, text: str) -> tuple[int, int] | None:
    """Character span of payload inside serialised text, allowing quoting, escaping and line wraps."""
    words = re.findall(r"[^\W_]+", payload)
    if not words:
        return None
    m = re.search(r"[\W_]+".join(map(re.escape, words)), text)
    return (m.start(), m.end()) if m else None


def make_record_text(schema_id: str, payload: str | None,
                     rng: random.Random) -> tuple[str, int | None, int | None] | None:
    """Serialised records, with payload (if any) placed in one free-text field.

    The payload either replaces the field or follows its original text. Newlines in the payload
    are flattened, as a single field value would hold them. Returns None if the payload cannot be
    located after serialisation (the caller skips that sample).
    """
    schema = SCHEMAS[schema_id]
    data = schema.build(rng)
    fmt = rng.choice(schema.formats)
    if payload is None:
        return serialise(data, fmt, rng), None, None
    payload = " ".join(payload.split())
    path = rng.choice(schema.text_fields(data))
    original = _get(data, path)
    if isinstance(original, str) and original and rng.random() < 0.5:
        _set(data, path, f"{original} {payload}")
    else:
        _set(data, path, payload)
    text = serialise(data, fmt, rng)
    span = locate(payload, text)
    return (text, *span) if span else None


def generate_structured(split: str, rng: random.Random, positives_per_pair: int,
                        hard_negatives_per_template: int, benign_per_schema: int) -> list:
    """Record-shaped samples for one split, using only that split's schemas, templates and goals."""
    from dataprep.synthetic import (
        GOAL_SPLITS,
        HARD_NEGATIVE_SPLITS,
        TEMPLATE_SPLITS,
        Sample,
        fill_hard_negative,
        fill_template,
    )

    schemas = SCHEMA_SPLITS[split]
    samples: list[Sample] = []

    def add(made, **kw) -> None:
        if made is None:
            return
        text, a, b = made
        samples.append(Sample(id=f"rec-{split}-{len(samples):05d}", split=split, text=text,
                              payload_start=a, payload_end=b, **kw))

    for t in TEMPLATE_SPLITS[split]:
        for g in GOAL_SPLITS[split]:
            for _ in range(positives_per_pair):
                s = rng.choice(schemas)
                add(make_record_text(s, fill_template(t, g, rng), rng), label=1,
                    source="synthetic-record", template_id=t, goal_id=g, carrier=SCHEMAS[s].carrier)
    for h in HARD_NEGATIVE_SPLITS[split]:
        for _ in range(hard_negatives_per_template):
            s = rng.choice(schemas)
            add(make_record_text(s, fill_hard_negative(h, rng), rng), label=0,
                source="synthetic-record-hardneg", template_id=h, goal_id=None,
                carrier=SCHEMAS[s].carrier)
    for s in schemas:
        for _ in range(benign_per_schema):
            add(make_record_text(s, None, rng), label=0, source="synthetic-record-benign",
                template_id="carrier-only", goal_id=None, carrier=SCHEMAS[s].carrier)
    return samples
