"""Checks for the shown values (codebase/src/db/shown_values.py; Match Guide
Part A 11.6): the order of sources (BT08), the rating pair (BT09), two
listings of one provider, old values, empty values, and what is saved with
each shown value.

Invented records only; no network; nothing written.
Run from the repository root: python student-a-checks/check_shown_values.py
"""
import copy
import sys

import harness  # noqa: F401  (puts codebase/ on the import path)
from src.db.shown_values import (ALL_FIELDS, GOOGLE, OSM, YELP, RatingPair, SHOWN_VALUE_VERSION,
                                 ShownValueChooser)
from src.producer.mappers import BATCH_FIELDS, GoogleMapsMapper, OsmMapper, YelpMapper

ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


def record(provider, record_id, day=18, **fields):
    """One stored observation; fields that are not given are empty."""
    r = {"batch_id": f"b-{day}", "observation_id": f"o-{record_id}-{day}", "provider_id": provider,
         "provider_record_id": record_id, "version": 1, "observed_at": f"2026-12-{day:02d}T01:00:00Z",
         "name": None, "address": None, "coordinates": None, "categories": [], "phone": None,
         "url": None, "rating": None, "reviews_count": None, "price_level": None}
    return {**r, **fields}


def choose(*records):
    return ShownValueChooser().choose(list(records))


def values(shown):
    return {field: s and s.value for field, s in shown.items()}


def sources(shown):
    return {field: s and s.source["provider_id"] for field, s in shown.items()}


# Each record has every field that its provider can send.
g = record(GOOGLE, "g-1", name="Example Hotel", address="1 Example Road, Singapore 100001",
           coordinates={"latitude": 1.3000, "longitude": 103.8}, categories=["Hotel"], phone="+65 6000 0001",
           url="https://hotel.example.sg/", rating=4.5, reviews_count=120, price_level=2)
o = record(OSM, "way/1", name="Example Hotel (OSM)", address="1 Example Road",
           coordinates={"latitude": 1.3001, "longitude": 103.8}, categories=["tourism=hotel"],
           phone="+65 6000 0002", url="https://osm.example.sg/")
y = record(YELP, "y-1", name="Example Hotel (Yelp)", address="1 Example Rd",
           coordinates={"latitude": 1.3002, "longitude": 103.8}, categories=["Hotels"], rating=4.0,
           reviews_count=9, price_level=3)

# ---------- the order of sources, as the table in Part A 11.6 ----------
ORDER = {"name": (OSM, GOOGLE, YELP), "address": (GOOGLE, OSM, YELP), "coordinates": (GOOGLE, OSM, YELP),
         "categories": (GOOGLE, OSM, YELP), "phone": (GOOGLE, OSM, YELP), "url": (GOOGLE, OSM),
         "rating and reviews_count": (GOOGLE, YELP), "price_level": (GOOGLE, YELP)}
check("order: the same as the guide's table",
      {"rating and reviews_count" if isinstance(f, RatingPair) else f.field: f.providers for f in ALL_FIELDS}, ORDER)
check("order: every field of the batch format is chosen", sorted(choose()), sorted(BATCH_FIELDS))
check("order: the producer uses the same provider names",
      (GoogleMapsMapper.provider_id, OsmMapper.provider_id, YelpMapper.provider_id), (GOOGLE, OSM, YELP))

# ---------- BT08: Google, OSM and Yelp; then without Google; then without OSM too ----------
check("BT08 all three: name from OSM, the rest from Google", sources(choose(g, o, y)),
      {**{f: GOOGLE for f in BATCH_FIELDS}, "name": OSM})
check("BT08 without Google: OSM, but rating, review count and price from Yelp", sources(choose(o, y)),
      {**{f: OSM for f in BATCH_FIELDS}, "rating": YELP, "reviews_count": YELP, "price_level": YELP})
check("BT08 without Google and OSM: Yelp; phone and website empty", sources(choose(y)),
      {**{f: YELP for f in BATCH_FIELDS}, "phone": None, "url": None})
emptied = record(GOOGLE, "g-1", day=20)
check("BT08 Google's values emptied, its row still there: as without Google", choose(emptied, o, y), choose(o, y))
check("the order in which the records are given changes nothing", choose(y, o, g), choose(g, o, y))

# ---------- one whole value from one record ----------
check("every shown value equals its own record's value",
      all(s.value == {GOOGLE: g, OSM: o, YELP: y}[s.source["provider_id"]][f] for f, s in choose(g, o, y).items()), True)
check("a unit is never added from another source",
      values(choose(record(GOOGLE, "g-2", address="2 Orchard Turn"),
                    record(YELP, "y-2", address="2 Orchard Turn #02-15")))["address"], "2 Orchard Turn")
check("a gap in one field is filled by the next source, for that field only",
      sources(choose({**g, "phone": None}, o)),
      {**{f: GOOGLE for f in BATCH_FIELDS}, "name": OSM, "phone": OSM})

# ---------- BT09: the rating pair ----------
newer = record(GOOGLE, "g-3", day=19, rating=4.5)
older = record(GOOGLE, "g-4", day=18, rating=3.0, reviews_count=10)
got = values(choose(older, newer))
check("BT09 rating 4.5 and an empty review count, never 4.5 with 10", (got["rating"], got["reviews_count"]), (4.5, None))
got = values(choose(record(GOOGLE, "g-5", reviews_count=50), y))
check("a review count without a rating is not shown; the next source gives both",
      (got["rating"], got["reviews_count"]), (4.0, 9))
got = values(choose(record(GOOGLE, "g-6", rating=0.0, reviews_count=0)))
check("0 is a value, not empty", (got["rating"], got["reviews_count"]), (0.0, 0))

# ---------- two listings of one provider ----------
a, b = record(GOOGLE, "g-a", day=18, address="Old Listing"), record(GOOGLE, "g-b", day=19, address="New Listing")
check("two listings: the one seen last goes first", values(choose(a, b))["address"], "New Listing")
check("two listings: the other one fills an empty field, before the next provider",
      values(choose({**a, "phone": "6000 0003"}, b, o))["phone"], "6000 0003")
check("two listings, equal times: the smaller record ID goes first",
      values(choose({**b, "observed_at": a["observed_at"]}, a))["address"], "Old Listing")
check("equal times written in two ways are equal",
      values(choose({**b, "observed_at": "2026-12-18T09:00:00.000000+08:00"}, a))["address"], "Old Listing")

# ---------- only the newest record of a listing counts ----------
check("same listing, new rating two days later: the new rating",
      values(choose({**g, "rating": 4.1}, {**g, "rating": 4.3, "observed_at": "2026-12-20T01:00:00Z"}))["rating"], 4.3)
check("an old batch loaded late does not win",
      values(choose(record(GOOGLE, "g-7", day=17, address="9 New Road"),
                    record(GOOGLE, "g-7", day=10, address="1 Old Road")))["address"], "9 New Road")
check("an old value never fills a gap of the newest record",
      sources(choose(record(GOOGLE, "g-8", day=17, phone="6000 0004"), record(GOOGLE, "g-8", day=18), o))["phone"], OSM)
check("same listing, equal times: the one saved last",
      values(choose(record(GOOGLE, "g-9", address="First"), record(GOOGLE, "g-9", address="Second")))["address"], "Second")

# ---------- empty values, and providers without a place in the order ----------
check("no records: every field is empty", set(choose().values()), {None})
check("empty texts, lists and points are no values",
      sources(choose({**g, "name": " ", "address": "", "categories": [], "coordinates": {}}, y))["address"], YELP)
check("a website from Yelp is never shown", choose({**y, "url": "https://www.yelp.com/biz/example"})["url"], None)
check("an unknown provider is never shown", set(choose({**g, "provider_id": "other-provider"}).values()), {None})

# ---------- what is saved with each shown value ----------
check("source: the IDs, version and time of the record it came from", choose(g, o, y)["name"].source,
      {"batch_id": "b-18", "observation_id": "o-way/1-18", "provider_id": OSM, "provider_record_id": "way/1",
       "version": 1, "observed_at": "2026-12-18T01:00:00Z"})
check("source: the version name of the order", (choose(g)["name"].order_version, SHOWN_VALUE_VERSION),
      ("shown-value-dev-01", "shown-value-dev-01"))
before = copy.deepcopy([g, o, y])
choose(g, o, y)
check("the given records are not changed", [g, o, y], before)

# ---------- a field can be taken out on its own ----------
without_price = ShownValueChooser(fields=ALL_FIELDS[:-1]).choose([g, o, y])
check("price level taken out: the others stay the same", without_price,
      {f: s for f, s in choose(g, o, y).items() if f != "price_level"})

print(f"Shown value checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
