"""Checks for the match index (src/db/match_index.py) and for listings that come
back (Match Guide Part A 8.1, 8.5 and 15).

1. The newest record of a listing counts, not the batch loaded last (BT13).
2. The matching keeps working after the end-of-project clear.
3. The database gives the same answers as the in-memory index, also for
   records that arrive late.
4. A search reads only the listings it picked, not the whole table.

Invented records only; no network; temporary databases only (deleted at the end).
Run from the repository root: python student-a-checks/check_match_index.py
"""
import json
import random
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import harness
from src.db.connection import db_connection, initialize_database
from src.db.match_index import _CURRENT, MatchIndex
from src.ingestion import ingest_batch
from src.resolution.staged import MatchPolicy, RepeatableIds, StagedResolver

NOW = datetime(2027, 1, 31, tzinfo=timezone.utc)
G, O, Y = "serpapi-google-maps", "openstreetmap", "serpapi-yelp"
HERE = (1.300000, 103.800000)
ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


def record(provider, rid, name, address, point=HERE, day=10, **more):
    out = {"provider_id": provider, "provider_record_id": rid, "tool_name": "example.search", "rank": 1,
           "observed_at": f"2026-12-{day:02d}T00:00:00Z", "name": name, "address": address,
           "coordinates": {"latitude": point[0], "longitude": point[1]}, "categories": [],
           "phone": None, "url": None, "raw_payload_hash": "sha256:example", "field_presence": ["name"],
           "retention_class": "permanent" if provider == O else "project-use"}
    return {**out, **more}


def batch(bid, *records):
    return {"schema_version": "poi-observation-batch/1.0", "batch_id": bid, "request_id": "request-" + bid,
            "captured_at": "2026-12-31T00:00:00Z",
            "query_context": {"domain": "hotel", "language": "en", "location_text": "Example Town"},
            "observations": [{"observation_id": f"o{i}", **r} for i, r in enumerate(records, 1)],
            "provider_errors": [], "extensions": {"country": "SG"}}


class Database:
    """One temporary database, filled through the normal saving code."""

    def __init__(self, folder, name, policy=MatchPolicy()):
        self.path = Path(folder) / name
        self.resolver = StagedResolver(policy, ids=RepeatableIds(prefix="poi_"))
        self.batches = 0
        with db_connection(self.path) as connection:
            initialize_database(connection)

    def save(self, *records):
        """Saves one batch: (status, [(rule, place, details changed, flags)])."""
        self.batches += 1
        bid = f"b{self.batches}"
        receipt = ingest_batch(batch(bid, *records), self.path, resolver=self.resolver, now=NOW)
        with db_connection(self.path) as connection:
            audits = [json.loads(r[0]) for r in connection.execute(
                "SELECT decision_json FROM poi_merge_audit WHERE batch_id = ? ORDER BY rowid", (bid,))]
        return receipt.status, [(a["rule_id"], a["assigned_poi_id"], a["drift_flags"], a["flags"]) for a in audits]

    def read(self, question):
        with db_connection(self.path) as connection:
            return question(MatchIndex(connection))

    def current(self, provider, rid):
        """(address text, version) of the listing's current details."""
        bundle = self.read(lambda index: index.source_current((provider, rid)))
        return bundle["raw"].get("address"), bundle["version"]

    def clear(self):
        """The end-of-project clear, as far as the match index is concerned:
        Google and Yelp rows are emptied; the rows, their IDs and versions stay."""
        with db_connection(self.path) as connection:
            connection.execute("BEGIN")
            connection.execute(
                "UPDATE poi_match_index SET exact_name_key=NULL, token_name_key=NULL, house_number=NULL, "
                "street=NULL, postcode=NULL, phone_key=NULL, website_key=NULL, latitude=NULL, longitude=NULL, "
                "fallback_key=NULL, bundle_json='{}' WHERE provider_id <> ?", (O,))


# ---------- 1. the newest record counts ----------
def newest_record_counts(folder):
    old, new = "1 Old Road", "9 New Road"
    db = Database(folder, "late.db")
    db.save(record(G, "g1", "Example Hotel", new, day=17))
    check("BT13 an old batch, loaded late: R1, with the flag", db.save(record(G, "g1", "Example Hotel", old, day=10)),
          ("committed", [("R1", "poi_0001", ["ADDRESS_CHANGED"], [])]))
    check("BT13 the newer address stays current", db.current(G, "g1"), (new, 1))
    check("BT13 a search finds the newer address only",
          [db.read(lambda i: len(i.bundles_by_address("9", "new rd"))),
           db.read(lambda i: len(i.bundles_by_address("1", "old rd")))], [1, 0])
    check("a really newer record does replace it", (db.save(record(G, "g1", "Example Hotel", "5 Newest Road", day=20))[1],
                                                    db.current(G, "g1")),
          ([("R1", "poi_0001", ["ADDRESS_CHANGED"], [])], ("5 Newest Road", 2)))

    db = Database(folder, "seen_again.db")
    db.save(record(G, "g1", "Example Hotel", new, day=5))
    db.save(record(G, "g1", "Example Hotel", new, day=17))
    db.save(record(G, "g1", "Example Hotel", old, day=10))
    check("details seen again on the 17th are newer than others of the 10th", db.current(G, "g1"), (new, 1))

    db = Database(folder, "one_batch.db")
    db.save(record(G, "g1", "Example Hotel", new, day=17), record(G, "g1", "Example Hotel", old, day=10))
    check("the same inside one batch", db.current(G, "g1"), (new, 1))
    db.save(record(G, "g1", "Example Hotel", old, day=17))
    check("equal times: the one saved last", db.current(G, "g1"), (old, 2))
    db.save(record(G, "g1", "Example Hotel", new, observed_at="2026-12-17T07:59:00+08:00"))
    check("times in another time zone are compared as moments", db.current(G, "g1"), (old, 2))


# ---------- 2. after the end-of-project clear ----------
def after_the_clear(folder):
    address = "1 Example Road, Singapore 111111"

    def cleared(name):
        db = Database(folder, name)
        db.save(record(G, "g1", "Example Hotel", address), record(O, "node/1", "Example Hotel", "1 Example Road"))
        db.clear()
        return db

    db = cleared("back.db")
    check("the emptied listing is in no search", db.read(lambda i: [b["source_key"] for _, b in i.bundles_near(HERE, 50)]),
          [(O, "node/1")])
    back = record(G, "g1", "Example Hotel", address, day=20)
    check("it comes back: same place, every value that appears again is flagged", db.save(back),
          ("committed", [("R1", "poi_0001", ["NAME_CHANGED", "ADDRESS_CHANGED", "LOCATION_CHANGED"], [])]))
    check("its details are the next version, and searchable",
          (db.current(G, "g1"), db.read(lambda i: len(i.place_bundles("poi_0001")))), ((address, 2), 2))
    check("a second time: nothing changed", db.save(back), ("committed", [("R1", "poi_0001", [], [])]))

    db = cleared("new.db")
    check("a new listing meets the place: matched through OpenStreetMap, and Google already had a listing there",
          db.save(record(G, "g2", "Example Hotel", address)),
          ("committed", [("R5", "poi_0001", [], ["SAME_PROVIDER_DUPLICATE_LISTING"])]))
    db = cleared("other_provider.db")
    check("no flag for a provider that had no listing there",
          db.save(record(Y, "y1", "Example Hotel", address)), ("committed", [("R5", "poi_0001", [], [])]))
    db = cleared("same_batch.db")
    status, rows = db.save(back, record(Y, "y1", "Example Hotel", "1 Example Road, Singapore 222222"))
    check("a later record of the same batch sees the returned details", (status, rows[1][0]), ("committed", "R7"))

    db = Database(folder, "only_google.db")
    db.save(record(G, "g1", "Example Hotel", address))
    db.clear()
    check("a place with only emptied listings is not found", db.save(record(Y, "y1", "Example Hotel", address))[1][0][0], "R4")


# ---------- 3. the database and the in-memory index agree ----------
def same_as_memory(folder):
    names = ["Example Hotel", "Example Hotel Singapore", "Joe's Inn", "River Hotel"]
    roads = ["1 Example Road", "1 Example Road #02-01", "2 Example Road", "1 Example Road, Singapore 111111", None]
    for visible in ("all", "exact_id_only"):
        policy, dice = MatchPolicy(same_batch_visibility=visible), random.Random("check_match_index")
        db, store = Database(folder, f"random_{visible}.db", policy), harness.MemoryStore(id_prefix="poi_")
        memory = StagedResolver(policy, ids=RepeatableIds(prefix="poi_"))
        differs, keys = [], set()
        for n in range(1, 41):
            records = [record(p := dice.choice((G, O, Y)), f"{p}-{dice.randrange(25)}", dice.choice(names),
                              dice.choice(roads), (1.3 + dice.randrange(4) / 2000, 103.8), dice.randrange(1, 29),
                              phone=dice.choice((None, "+65 6123 4567", "+65 6765 4321")))
                       for _ in range(6)]
            keys |= {(r["provider_id"], r["provider_record_id"]) for r in records}
            answer = memory.resolve_detailed(batch(f"b{n}", *records), store)
            store.commit(answer.overlay)
            want = [(o.record["rule_id"], o.commit["assigned_poi_id"], o.record["drift_flags"], o.record["flags"])
                    for o in answer.outcomes]
            if db.save(*records) != ("committed", want):
                differs.append(n)
        check(f"{visible}: 240 records, the same answers", differs, [])

        def details(bundle):
            raw = bundle["raw"]
            return [bundle["version"], bundle["seen_at"], raw["name"], raw["address"], raw["phone"], raw["coordinates"]]
        check(f"{visible}: the same current details for every listing",
              [k for k in sorted(keys) if db.read(lambda i: details(i.source_current(k))) != details(store.source_current(k))], [])


# ---------- 4. only the picked listings are read ----------
def no_full_scan(folder):
    db = Database(folder, "plan.db")
    sources = "SELECT provider_id, provider_record_id FROM poi_match_index WHERE exact_name_key = ?"
    with db_connection(db.path) as connection:
        plan = [r[3] for r in connection.execute("EXPLAIN QUERY PLAN " + _CURRENT.format(sources=sources), ("x", "{}"))]
    check("every step on the match index uses an index",
          [step for step in plan if step.startswith("SCAN") and "picked" not in step], [])


with tempfile.TemporaryDirectory() as temporary:
    for part in (newest_record_counts, after_the_clear, same_as_memory, no_full_scan):
        part(temporary)
print(f"Match index checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
