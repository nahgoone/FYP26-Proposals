"""Checks for the fallback key and rule R2 (Match Guide Part A 8.1; BT24 to BT30).

R2 recognises a returning record that has no listing ID. It cannot act in the
database yet, because the shared batch format still requires an ID, so these
checks run on the in-memory index. The key itself is already saved in the
database for every record with a name and a map point; the last part checks that.

Invented records only; no network; temporary databases only (deleted at the end).
Run from the repository root: python student-a-checks/check_fallback_key.py
"""
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import harness
from src.db.connection import db_connection, initialize_database
from src.db.match_index import MatchIndex
from src.ingestion import ingest_batch
from src.resolution.staged import MatchPolicy, RepeatableIds, StagedResolver
from src.resolution.staged.fallback_key import fallback_key_of

G, O, Y = "serpapi-google-maps", "openstreetmap", "serpapi-yelp"
G0, Gn = (1.304000, 103.832000), (1.304050, 103.832000)
FULL = "2 Orchard Turn #02-15 Singapore 238801"
WORKING, WRITTEN = MatchPolicy(), MatchPolicy.as_written()
ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


def obs(rid, name="Example Cafe", address=FULL, point=G0, provider=G, phone=None, cats=("Cafe",), day=10):
    return {"rank": 1, "provider_id": provider, "provider_record_id": rid, "tool_name": "example.search",
            "observed_at": f"2026-12-{day:02d}T00:00:00Z", "name": name, "address": address, "phone": phone,
            "url": None, "coordinates": point and {"latitude": point[0], "longitude": point[1]},
            "categories": list(cats), "raw_payload_hash": "sha256:example", "field_presence": ["name"],
            "retention_class": "project-use"}


def batch(bid, *records):
    return {"schema_version": "poi-observation-batch/1.0", "batch_id": bid, "request_id": "request-" + bid,
            "captured_at": "2026-12-30T00:00:00Z",
            "query_context": {"domain": "restaurant", "language": "en", "location_text": "Example Town"},
            "observations": [{"observation_id": f"o{i}", **r} for i, r in enumerate(records, 1)],
            "provider_errors": [], "extensions": {"country": "SG"}}


def run(*batches, policy=WORKING, ready=None):
    """Runs the batches one after the other: (the last decision record, the store)."""
    store = ready or harness.MemoryStore(id_prefix="poi_")
    resolver = StagedResolver(policy, ids=RepeatableIds(prefix="poi_"))
    for n, records in enumerate(batches, 1):
        answer = resolver.resolve_detailed(batch(f"b{n}", *records), store)
        store.commit(answer.overlay)
    return answer.outcomes[-1].record, store


def seeded(*records):
    """A store in which every record is a place of its own."""
    store = harness.MemoryStore(id_prefix="seed_")
    for n, r in enumerate(records):
        r = {"observation_id": f"s{n}", **r}
        store.new_place(harness.clean_observation(r, "restaurant", "seed", WORKING), "SEED")
    return store


def key(**change):
    return fallback_key_of(harness.clean_observation({"observation_id": "o", **obs(None, **change)}, "restaurant", "b", WORKING))


# ---------- the key itself ----------
check("the five parts", key(cats=("Coffee  Shop", "Bakery", "bakery")),
      "serpapi-google-maps | example cafe | 1.30400,103.83200 | 02-15 | bakery,coffee shop")
check("no unit and no category", key(address="2 Orchard Turn", cats=()),
      "serpapi-google-maps | example cafe | 1.30400,103.83200 | - | -")
check("a unit that cannot be read", key(address="2 Orchard Turn, #03-47 / 57").split(" | ")[3], "unreadable")
check("no map point: no key", key(point=None), None)

# ---------- when R2 may join a record ----------
rec, store = run([obs(None)], [obs(None)])
check("BT24 the record comes back", (rec["rule_id"], rec["outcome"], len(store.places), len(store.sources),
                                     len(store.seen_in)), ("R2", "MATCH", 1, 1, 2))
check("BT24 the listing has an internal name and no ID", [(k, s["versions"][-1]["provider_record_id"])
                                                          for k, s in store.sources.items()], [(("no-id", "b1/o1"), None)])
rec, store = run([obs(None)], [obs(None, address=FULL.replace("238801", "238802"))])
check("BT25 another postcode", (rec["rule_id"], len(store.places)), ("R7", 2))
three = [obs(None, address="2 Orchard Turn"), obs("g2", "Joe's Cafe", "2 Orchard Turn #01-01", Gn),
         obs("g3", "Bob's Cafe", "2 Orchard Turn #03-20", Gn)]
for policy, want in ((WRITTEN, "R6"), (WORKING, "R8")):
    rec, _ = run([obs(None, address="2 Orchard Turn")], policy=policy, ready=seeded(*three))
    check(f"BT26 a missing unit in a building with several units ({policy.name})", rec["rule_id"], want)
rec, _ = run([obs(None, phone="+65 6123 4567")], [obs(None, phone="+65 6765 4321")])
check("BT27 only the phone differs", (rec["rule_id"], rec["drift_flags"]), ("R2", ["PHONE_CHANGED"]))
rec, _ = run([obs(None, address="2 Orchard Turn")],
             ready=seeded(obs(None, address="2 Orchard Turn"), obs(None, address="2 Orchard Turn")))
check("BT28 two owners: never pick one", rec["rule_id"], "R6")
rec, _ = run([obs(None, address=None)], ready=seeded(obs(None, address=None), obs(None, address=None)))
check("two owners, no address at all", rec["rule_id"], "R6")
rec, store = run([obs(None, point=None)], [obs(None, point=None)])
check("BT29 no map point, no key", (rec["rule_id"], len(store.places)), ("R8", 2))
rec, store = run([obs("G42")], [obs(None, phone="+65 6123 4567")])
check("BT30 it joins the listing that has an ID, and that ID stays",
      (rec["rule_id"], [(k, s["versions"][-1]["provider_record_id"]) for k, s in store.sources.items()]),
      ("R2", [((G, "G42"), "G42")]))
unreadable = obs(None, address="2 Orchard Turn, #03-47 / 57")
check("two units that cannot be read never join", run([unreadable], [unreadable])[0]["rule_id"], "R8")
check("rule R2 switched off", run([obs(None)], [obs(None)], policy=MatchPolicy(r2_fallback_key=False))[0]["rule_id"], "R5")
check("inside one batch too", run([obs(None), obs(None)])[0]["rule_id"], "R2")
rec, _ = run([obs("G42", day=10)], [obs("G42", name="New Cafe", day=12)], [obs(None, day=13)])
check("the key of an older version does not count", rec["rule_id"] != "R2", True)
rec, _ = run([obs("G42")], [obs(None, provider=Y)])
check("another provider has another key", rec["rule_id"], "R5")
missing = MatchPolicy(missing_unit_accepted=True)
rec, _ = run([obs(None, address="2 Orchard Turn")], policy=missing, ready=seeded(*three))
check("candidate rule C never works inside R2", rec["rule_id"] != "R2", True)
crowd = seeded(obs(None, address="2 Orchard Turn"),
               *(obs(f"g{i}", f"Shop {i}", "2 Orchard Turn", Gn) for i in range(100)))
rec, _ = run([obs(None, address="2 Orchard Turn")], ready=crowd)
check("the address search is cut off: R2 does not apply", rec["rule_id"] != "R2", True)
check("a match by the normal rules to a place of the same provider is flagged as a second listing",
      [run([obs(first)], [obs(None, cats=("Bar",))])[0]["flags"] for first in ("g1", None)],
      [["SAME_PROVIDER_DUPLICATE_LISTING"]] * 2)

# ---------- the key in the database ----------
with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "keys.db"
    with db_connection(path) as connection:
        initialize_database(connection)
    now = datetime(2026, 12, 31, tzinfo=timezone.utc)

    def save(bid, *records):
        receipt = ingest_batch(batch(bid, *records), path, resolver=StagedResolver(ids=RepeatableIds(prefix=bid)), now=now)
        return receipt.status, [e["code"] for e in receipt.errors]

    check("records with an ID are saved", save("b1", obs("G42"), obs("G43", point=None)), ("committed", []))
    with db_connection(path) as connection:
        check("the key is saved when there is a map point",
              [r[0] for r in connection.execute("SELECT fallback_key FROM poi_match_index ORDER BY provider_record_id")],
              [key(), None])
        check("the database finds the listing by its key", MatchIndex(connection).fallback_key_sources(key()),
              [((G, "G42"), "b10001")])
    check("BT31 an empty text as an ID is refused", save("b2", obs(""))[0], "rejected")
    check("no ID at all is still refused: Zonghan's half is not built", save("b3", obs(None))[0], "rejected")

print(f"Fallback key checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
