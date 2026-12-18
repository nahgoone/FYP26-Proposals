"""Checks for the default policy and the parts added with the class layout:
R2 (backup key), P2 (one kind of location evidence, off by default), which
records of the same batch a record can see, the decision and audit format, and
that a rule class can be taken out without touching the others.

Invented records only; no network; nothing written.
Run from the repository root: python student-a-checks/check_switches.py
"""
import sys

import harness
from harness import MemoryStore, RunSettings, run
from src.resolution.staged import DEFAULT_POLICY, MatchPolicy, RepeatableIds, StagedResolver
from src.resolution.staged.safeguards import Designators, KnownDisagreement, Safeguards

ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


G, O, Y = "serpapi-google-maps", "openstreetmap", "serpapi-yelp"
HERE, NEAR = (1.3000, 103.8000), (1.3001, 103.8001)       # about 16 m apart
n = 0


def obs(pid, rid, name, address=None, point=None, phone=None):
    global n
    n += 1
    return {"observation_id": f"obs-{n}", "rank": 1, "provider_id": pid, "provider_record_id": rid,
            "tool_name": "example.search", "observed_at": "2026-12-18T00:00:00Z", "name": name,
            "address": address, "coordinates": None if point is None else {"latitude": point[0], "longitude": point[1]},
            "phone": phone, "url": None, "categories": [], "raw_payload_hash": f"sha256:{n}",
            "retention_class": "project-use"}


def batch(bid, domain, *observations, country="SG"):
    return {"schema_version": "poi-observation-batch/1.0", "batch_id": bid, "request_id": "r-" + bid,
            "captured_at": "2026-12-18T00:00:00Z", "query_context": {"domain": domain},
            "observations": list(observations), "extensions": {"country": country}}


# ---------- the default policy ----------
check("default: X2 relaxation on", DEFAULT_POLICY.x2_same_address, True)
check("default: R2 on", DEFAULT_POLICY.r2_fallback_key, True)
check("default: country from the producer", DEFAULT_POLICY.country_source, "producer")
check("default: switched-off rules stay off",
      [DEFAULT_POLICY.p2_one_location, DEFAULT_POLICY.t2_phone_rule, DEFAULT_POLICY.t4_large_places,
       DEFAULT_POLICY.possible_duplicate_rule, DEFAULT_POLICY.street_word_swaps,
       DEFAULT_POLICY.name_filler_words, DEFAULT_POLICY.name_branch_tag], [False] * 7)
check("as written: R2 and the X2 relaxation off",
      (MatchPolicy.as_written().r2_fallback_key, MatchPolicy.as_written().x2_same_address), (False, False))

# ---------- R2: a record with no listing ID comes back ----------
addr = "5 Example Road, Singapore 123456"
for policy, want_rule, want_sources in ((MatchPolicy(name="r2_on"), "R2", 1),
                                        (MatchPolicy(name="r2_off", r2_fallback_key=False), "R5", 2)):
    store, dec, com, notes, fails, _ = run([batch("a1", "restaurant", obs(Y, None, "Example Bistro", addr, HERE)),
                                            batch("a2", "restaurant", obs(Y, None, "Example Bistro", addr, HERE))],
                                           policy)
    check(f"{policy.name}: second appearance", (dec[1]["rule_id"], dec[1]["outcome"]), (want_rule, "MATCH"))
    check(f"{policy.name}: same place", com[0]["assigned_poi_id"] == com[1]["assigned_poi_id"], True)
    check(f"{policy.name}: listings stored", len(store.sources), want_sources)
store, dec, *_ = run([batch("b1", "restaurant", obs(Y, None, "Example Bistro", None, HERE)),
                      batch("b2", "restaurant", obs(Y, None, "Example Bistro", None, HERE))], DEFAULT_POLICY)
check("R2: no key without an address (Part B TC30 still holds)", dec[1]["rule_id"] != "R2", True)
store, dec, *_ = run([batch("c1", "restaurant", obs(G, "g-1", "Example Bistro", addr, HERE)),
                      batch("c2", "restaurant", obs(G, "g-1", "Example Bistro", addr, HERE))], DEFAULT_POLICY)
check("a record with a listing ID still uses R1", dec[1]["rule_id"], "R1")
idx = MemoryStore()
p1 = idx.new_place(harness.clean_observation(obs(Y, None, "Example Bistro", addr, HERE), "restaurant", "s1",
                                             DEFAULT_POLICY, "SG"), "SEED", fallback_key="k")
p2 = idx.new_place(harness.clean_observation(obs(Y, None, "Example Bistro", addr, NEAR), "restaurant", "s2",
                                             DEFAULT_POLICY, "SG"), "SEED", fallback_key="k")
inc = harness.clean_observation(obs(Y, None, "Example Bistro", addr, HERE), "restaurant", "s3", DEFAULT_POLICY, "SG")
r = StagedResolver(DEFAULT_POLICY)
r.known.fallback.key_for = lambda record: "k"
check("R2: a key with two owners is not used", (r.known.check(inc, idx) is None), True)

# ---------- P2 (off by default): same name, point close, no address on one side ----------
for policy, want in ((MatchPolicy(name="p2_off"), "R8"), (MatchPolicy(name="p2_on", p2_one_location=True), "R5")):
    store, dec, *_ = run([batch("d1", "hotel", obs(G, "g-2", "Example Lodge", "7 Example Road, Singapore 123457", HERE)),
                          batch("d2", "hotel", obs(O, "node/2", "Example Lodge", None, NEAR))], policy)
    check(f"{policy.name}: OSM record with no address", dec[1]["rule_id"], want)
    if want == "R5":
        check("p2_on: the accept rule is named P2",
              dec[1]["candidate_evidence"][0]["accept_rule"], "P2")
p2 = MatchPolicy(name="p2_unit", p2_one_location=True)
store, dec, *_ = run([batch("e1", "hotel", obs(G, "g-3", "Example Lodge", "7 Example Road, #02-01, Singapore 123457", HERE)),
                      batch("e2", "hotel", obs(O, "node/3", "Example Lodge", None, NEAR))], p2)
check("p2_on: a unit on one side still blocks (G3)", dec[1]["outcome"], "AMBIGUOUS")

# ---------- records of the same batch ----------
for vis, want in (("all", "R5"), ("exact_id_only", "R4")):
    policy = MatchPolicy(name=vis, same_batch_visibility=vis)
    store, dec, *_ = run([batch("f1", "hotel", obs(G, "g-4", "Example Inn", "9 Example Road, Singapore 123458", HERE),
                                obs(O, "way/4", "Example Inn", "9 Example Road", NEAR))], policy)
    check(f"same batch ({vis}): Google then OpenStreetMap, same new hotel", dec[1]["rule_id"], want)

# ---------- the plan: decision words, empty confidence, audit records, index ----------
r = StagedResolver(DEFAULT_POLICY, ids=RepeatableIds())
res = r.resolve_detailed(batch("g1", "hotel", obs(G, "g-5", "Example Inn", "9 Example Road, Singapore 123458", HERE),
                               obs(O, "way/5", "Example Inn", "9 Example Road", NEAR),
                               obs(G, "g-6", "Example Inn", "9 Example Road, #03-01, Singapore 123458", NEAR)),
                         MemoryStore())
plan = res.plan_dict()
check("plan: decision words", [a["decision"] for a in plan["assignments"]], ["new_entity", "match", "ambiguous"])
check("plan: confidence is empty", {a["confidence"] for a in plan["assignments"]}, {None})
check("plan: the unsure record has its own unresolved place",
      [p["status"] for p in plan["new_pois"]], ["normal", "unresolved"])
check("plan: one audit record per decision, linked by ID",
      [a["merge_audit_id"] for a in plan["assignments"]] == [a["merge_audit_id"] for a in plan["audits"]], True)
check("plan: audit records keep no distances in metres",
      any(b["evidence"]["distance_m"] is not None for a in plan["audits"]
          for e in a["decision_json"]["candidate_evidence"] for b in e.get("bundles", [])), False)
check("plan: audit records hold no names or addresses",
      "Example Inn" in str(plan["audits"]) or "Example Road" in str(plan["audits"]), False)
check("plan: one index entry per listing", len(plan["match_index"]), 3)
check("plan: the same input gives the same audit IDs",
      [a["merge_audit_id"] for a in StagedResolver(DEFAULT_POLICY, ids=RepeatableIds()).resolve_detailed(
          batch("g1", "hotel", *[dict(o) for o in res.batch["observations"]]), MemoryStore()).plan_dict()["audits"]],
      [a["merge_audit_id"] for a in plan["audits"]])

# ---------- a rule class can be taken out on its own ----------
r = StagedResolver(DEFAULT_POLICY)
check("safeguards: three checks by default", [s.code for s in r.safeguards.checks], ["G7", "G4", "G3"])
r.safeguards = Safeguards(DEFAULT_POLICY, checks=(Designators, KnownDisagreement))
check("safeguards: G3 removed, the others stay", [s.code for s in r.safeguards.checks], ["G7", "G4"])
check("searches: six by default", [s.name for s in StagedResolver().finder.searches],
      ["location", "name", "address", "postcode", "phone", "website"])

print(f"Switch and format checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
