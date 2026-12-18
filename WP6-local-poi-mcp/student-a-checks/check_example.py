"""The small worked example: two invented batches through the staged resolver.

For each batch it records what the resolver looked up in storage, the plan it
returned, and the stored places afterwards. With --write it saves these into
codebase/synthetic-data/fixtures/staged_example/; without it, it rebuilds them
and checks they match the saved files exactly.
No network. Run from the repository root:
  python student-a-checks/check_example.py            (check)
  python student-a-checks/check_example.py --write    (rewrite the saved files)
"""
import json
import sys
from pathlib import Path

import harness
from src.models.contracts import POIObservationBatchV1
from src.resolution.staged import DEFAULT_POLICY, RepeatableIds, StagedResolver

FOLDER = harness.CODEBASE / "synthetic-data" / "fixtures" / "staged_example"
G, Y = "serpapi-google-maps", "serpapi-yelp"


# The fields listed in field_presence, in the producer's order (src/producer/mappers.py).
FIELD_ORDER = ("name", "address", "coordinates", "categories", "phone", "url",
               "rating", "reviews_count", "price_level")


def obs(oid, rank, pid, rid, name, address, lat, lon, phone=None):
    record = {"observation_id": oid, "rank": rank, "provider_id": pid, "provider_record_id": rid,
              "tool_name": "gmap.search" if pid == G else "yelp.search", "observed_at": "2026-12-18T01:00:00Z",
              "name": name, "address": address, "coordinates": {"latitude": lat, "longitude": lon},
              "categories": [], "phone": phone, "url": None, "raw_payload_hash": f"sha256:example-{oid}",
              "retention_class": "project-use"}
    # Which fields the provider gave a value for (required by the WP6 batch format).
    record["field_presence"] = [f for f in FIELD_ORDER if record.get(f) not in (None, "", [], {})]
    return record


def batch(bid, *observations):
    return {"schema_version": "poi-observation-batch/1.0", "batch_id": bid, "request_id": "request-" + bid,
            "captured_at": "2026-12-18T01:00:00Z",
            "query_context": {"domain": "restaurant", "language": "en", "location_text": "Example Town"},
            "observations": list(observations),
            "provider_errors": [],        # no provider search failed (required by the WP6 batch format)
            "extensions": {"country": "SG"}}


BATCHES = [
    batch("example-batch-1",
          obs("b1-google-1", 1, G, "g-noodle-1", "Example Noodle House", "1 Example Street, Singapore 100001",
              1.300000, 103.800000, "+65 6000 0001")),
    batch("example-batch-2",
          # the same Google listing again
          obs("b2-google-1", 1, G, "g-noodle-1", "Example Noodle House", "1 Example Street, Singapore 100001",
              1.300000, 103.800000, "+65 6000 0001"),
          # the same place on Yelp: same name, same address, 11 m away
          obs("b2-yelp-1", 1, Y, "y-noodle-1", "Example Noodle House", "1 Example St, Singapore 100001",
              1.300100, 103.800000),
          # same name, 11 m away, but with a unit the stored listings do not have: not sure
          obs("b2-yelp-2", 2, Y, "y-noodle-2", "Example Noodle House", "1 Example St, #02-05, Singapore 100001",
              1.300000, 103.800100)),
]


class LoggedStore:
    """Passes every lookup through to the store and writes down what was asked."""

    def __init__(self, store):
        self.store, self.log = store, []

    def __getattr__(self, name):
        attr = getattr(self.store, name)
        if name not in {"source_owners", "source_current", "fallback_key_sources", "bundles_near", "bundles_by_name",
                        "bundles_by_address", "bundles_by_postcode", "bundles_by_phone", "bundles_by_website",
                        "place_bundles", "place", "places_by_alias", "alias_hit", "is_verified_different"}:
            return attr

        def call(*args):
            got = attr(*args)
            self.log.append({"lookup": name, "asked": [asked(a) for a in args],
                             "found": summary(got)})
            return got
        return call


def asked(arg):
    if isinstance(arg, tuple):
        return list(arg)
    if isinstance(arg, dict) and "exact_key" in arg:     # a cleaned name: show its key only
        return arg["exact_key"]
    return arg


def summary(got):
    if isinstance(got, bool) or got is None:
        return got
    if isinstance(got, (set, list)):
        return sorted({label(item) for item in got})
    return label(got)


def label(item):
    """A place ID, or 'place: listing' for a stored listing; never names or addresses."""
    if isinstance(item, tuple):                  # (poi_id, listing)
        return f"{item[0]}: {label(item[1])}"
    if isinstance(item, dict):
        key = item.get("source_key")
        if key is not None:
            return " ".join(key) if isinstance(key, (list, tuple)) else str(key)
        return item.get("poi_id") or "one record"
    return item


def dedupe(log):
    out = []
    for entry in log:
        if entry not in out:
            out.append(entry)
    return out


def walkthrough():
    store = harness.MemoryStore(id_prefix="poi_")
    resolver = StagedResolver(DEFAULT_POLICY, ids=RepeatableIds(prefix="poi_"))
    steps = []
    for b in BATCHES:
        POIObservationBatchV1.model_validate(b)
        logged = LoggedStore(store)
        resolution = resolver.resolve_detailed(b, logged)
        store.commit(resolution.overlay)                     # storage writes the plan
        steps.append({
            "batch_id": b["batch_id"],
            "lookups": dedupe(logged.log),
            "decisions": [{"observation_id": o.record["observation_ref"]["observation_id"],
                           "rule": o.record["rule_id"], "outcome": o.record["outcome"],
                           "poi_id": o.commit["assigned_poi_id"]} for o in resolution.outcomes],
            "plan": resolution.plan_dict(),
            "stored_afterwards": [
                {"poi_id": pid, "status": place["status"],
                 "listings": sorted(f"{key[0]} {key[1]}" for key, src in store.sources.items()
                                    if src["poi_id"] == pid)}
                for pid, place in sorted(store.places.items())],
        })
    return steps


def text(value):
    return json.dumps(value, ensure_ascii=False, indent=1) + "\n"


def main(argv):
    files = {f"{b['batch_id']}.json": text(b) for b in BATCHES}
    files["walkthrough.json"] = text(walkthrough())
    if "--write" in argv:
        FOLDER.mkdir(parents=True, exist_ok=True)
        for name, body in files.items():
            (FOLDER / name).write_text(body, encoding="utf-8")
        print("written:", ", ".join(files))
        return 0
    ok = fail = 0
    for name, body in files.items():
        path = FOLDER / name
        if path.is_file() and path.read_text(encoding="utf-8") == body:
            ok += 1
        else:
            fail += 1
            print(f"FAIL {name}: the saved file differs from a fresh run")
    print(f"Worked example checks: {ok} passed, {fail} failed")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
