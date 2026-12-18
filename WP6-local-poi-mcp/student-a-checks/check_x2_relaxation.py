"""Checks for the X2 relaxation switch (policy.x2_same_address).

Three small invented cases, each run with the switch OFF (Part A 9.4 as
written) and ON (the adopted relaxation):
  1. Different name at the same address, 340 m apart (like a dome inside a
     garden): OFF stays "still possible" (AMBIGUOUS);
     ON is ruled out by X2_SAME_ADDRESS (NEW, R9).
  2. Same name at the same address, 340 m apart: never ruled out by X2,
     OFF or ON (X2 needs a different name).
  3. A trusted alias at the same address and spot: never ruled out, and still
     matched by P1, OFF or ON (an alias is not a "different name").
No network, no files written.
"""
import sys

import harness
from harness import RunSettings, apply, build_record, clean_observation, decide
PilotStore = harness.MemoryStore

OFF = RunSettings(name="A_main")
ON = RunSettings(name="X_x2_same_address", x2_same_address=True)
G = "serpapi-google-maps"
P0_, P340 = (1.300000, 103.8), (1.303060, 103.8)     # about 340 m apart
ADDR = "18 Example Gardens Dr, Singapore 018953"

ok = fail = 0
n = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


def obs(rid, name, address, point):
    global n
    n += 1
    return {"observation_id": f"obs-{n}", "rank": 1, "provider_id": G, "provider_record_id": rid,
            "observed_at": "2026-12-16T00:00:00Z", "name": name, "address": address,
            "coordinates": {"latitude": point[0], "longitude": point[1]},
            "phone": None, "url": None, "categories": []}


def process(store, o, settings):
    inc = clean_observation(o, "attraction", "b", settings, declared_country="SG")
    result = decide(inc, store, settings)
    rec = build_record(inc, result, settings)
    commit = apply(store, inc, result, rec)
    return rec, commit


def entry(rec, poi):
    return next(e for e in rec["candidate_evidence"] if e["candidate_poi_id"] == poi)


for settings, label in ((OFF, "OFF"), (ON, "ON")):
    # 1. Different name, same address, 340 m apart.
    s = PilotStore()
    whole = process(s, obs("W1", "Example Gardens", ADDR, P0_), settings)[1]["assigned_poi_id"]
    rec, _ = process(s, obs("W2", "Example Dome", ADDR, P340), settings)
    e = entry(rec, whole)
    want = (("STILL_POSSIBLE", [None], "AMBIGUOUS") if label == "OFF"
            else ("RULED_OUT", ["X2_SAME_ADDRESS"], "NEW"))
    check(f"1 {label} different name, same address", (e["box"], list(e["ruled_out_by"].values()), rec["outcome"]), want)
    if label == "ON":
        check("1 ON rule R9", rec["rule_id"], "R9")

    # 2. Same name, same address, 340 m apart: X2 never applies.
    s = PilotStore()
    first = process(s, obs("S1", "Example Hotel", ADDR, P0_), settings)[1]["assigned_poi_id"]
    rec, _ = process(s, obs("S2", "Example Hotel", ADDR, P340), settings)
    e = entry(rec, first)
    check(f"2 {label} same name, same address", (list(e["ruled_out_by"].values()), rec["outcome"]), ([None], "AMBIGUOUS"))

    # 3. Trusted alias, same address, same spot: matched by P1, never ruled out.
    s = PilotStore()
    p = process(s, obs("T1", "Example Hotel", ADDR, P0_), settings)[1]["assigned_poi_id"]
    s.add_trusted_alias(p, "Example Inn", source="independent verification (fixture)", date="2026-12-16", language="en")
    rec, _ = process(s, obs("T2", "Example Inn", ADDR, P0_), settings)
    e = entry(rec, p)
    check(f"3 {label} trusted alias", (e["accept_rule"], list(e["ruled_out_by"].values()), rec["outcome"]),
          ("P1", [None], "MATCH"))

print(f"X2 relaxation checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
