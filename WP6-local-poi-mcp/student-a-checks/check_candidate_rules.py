"""Checks for the candidate rules A, B and C (Match Guide Part A 9.3; Part B:
BT32 to BT38). They are not adopted: every switch is off by default, and these
checks switch them on one at a time.

Invented records only; no network; nothing written.
Run from the repository root: python student-a-checks/check_candidate_rules.py
"""
import itertools
import sys

from harness import MemoryStore, apply, build_record, clean_observation, decide
from src.resolution.staged import DEFAULT_POLICY, MatchPolicy

ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


RULE_A = dict(p2_one_location=True)
RULE_B = dict(name_filler_words=True, name_branch_tag=True, street_word_swaps=True)
RULE_C = dict(missing_unit_accepted=True)
OFF = DEFAULT_POLICY
A, B, C = (MatchPolicy(name=n, **kw) for n, kw in (("A", RULE_A), ("B", RULE_B), ("C", RULE_C)))
AC, ABC = MatchPolicy(name="AC", **RULE_A, **RULE_C), MatchPolicy(name="ABC", **RULE_A, **RULE_B, **RULE_C)

G, O, Y = "serpapi-google-maps", "openstreetmap", "serpapi-yelp"
G0, G1, Gn = (1.300000, 103.8), (1.300100, 103.8), (1.300050, 103.8)
n = 0


def obs(provider, name, address, point):
    global n
    n += 1
    return {"observation_id": f"obs-{n}", "rank": 1, "provider_id": provider, "provider_record_id": f"id-{n}",
            "observed_at": "2026-12-18T00:00:00Z", "name": name, "address": address, "phone": None, "url": None,
            "coordinates": None if point is None else {"latitude": point[0], "longitude": point[1]}, "categories": []}


def decisions(policy, *records):
    """Decides the records one after the other: [(rule, place)], and the last decision record."""
    store, out = MemoryStore(), []
    for o in records:
        inc = clean_observation(o, "restaurant", "b", policy)
        result = decide(inc, store, policy)
        rec = build_record(inc, result, policy)
        out.append((rec["rule_id"], apply(store, inc, result, rec)["assigned_poi_id"]))
    return out, rec


def last_rule(policy, *records):
    return decisions(policy, *records)[0][-1][0]


# ---------- A: one kind of location evidence is enough ----------
museum = [obs(G, "Example Museum", "1 Example Road", G0), obs(O, "Example Museum", None, G1)]
check("BT32 A on: no address, but close", last_rule(A, *museum), "R5")
check("BT32 A off", last_rule(OFF, *museum), "R8")

# ---------- B: small differences in names and street words ----------
hotel = [obs(G, "Example Hotel Singapore", "1 Example Road", G0), obs(O, "Example Hotel", "1 Example Road", G1)]
rows, rec = decisions(B, *hotel)
check("BT33 B on: an extra word", (rows[-1][0], rec["candidate_evidence"][0]["bundles"][0]["evidence"]["name"]),
      ("R5", "CORE_EQUIVALENT"))
check("BT33 B off", last_rule(OFF, *hotel), "R9")
wings = [obs(G, "Sample Cafe (East Wing)", "1 Example Road", G0), obs(Y, "Sample Cafe", "1 Example Road", Gn),
         obs(G, "Sample Cafe (West Wing)", "1 Example Road", G1)]
rows, _ = decisions(B, *wings)
check("BT34 B on: a label alone never joins", ([r for r, _ in rows], len({p for _, p in rows})), (["R4", "R8", "R8"], 3))
for part in ("Gardens by the Bay - Flower Dome", "Gardens by the Bay (Flower Dome)"):
    check(f"BT35 B on: {part}", last_rule(B, obs(G, "Gardens by the Bay", "18 Example Drive", G0),
                                          obs(O, part, "18 Example Drive", G1)), "R8")
check("B on: street words", last_rule(B, obs(G, "Example Laksa", "51 E Example Rd", G0),
                                      obs(Y, "Example Laksa", "51 East Example Road", G1)), "R5")

# ---------- C: a missing unit is accepted, a different unit never ----------
unit = obs(G, "Example Cafe", "2 Orchard Turn #02-15", G0)
none = obs(Y, "Example Cafe", "2 Orchard Turn", G1)
check("BT36 C on: the unit is missing", last_rule(C, unit, none), "R5")
check("BT36 C off", last_rule(OFF, unit, none), "R8")
check("BT37a C on: another unit", last_rule(C, unit, obs(Y, "Example Cafe", "2 Orchard Turn #03-01", G1)), "R7")
check("BT37b C on: two possible places", last_rule(C, unit, obs(G, "Example Cafe", "2 Orchard Turn #01-01", Gn), none), "R6")
check("C on: a unit that cannot be read still fails", last_rule(C, unit, obs(Y, "Example Cafe", "2 Orchard Turn #24", G1)), "R8")
no_point = obs(Y, "Example Cafe", "2 Orchard Turn", None)
check("C never changes rule A: a needed unit is missing and there is no map point", last_rule(AC, unit, no_point), "R8")
check("A alone, the same record with its unit", last_rule(A, unit, obs(Y, "Example Cafe", "2 Orchard Turn #02-15", None)), "R5")

# ---------- BT38: a hotel and a restaurant with the same name ----------
where = "18 Example Drive"
check("BT38a B on: different names", last_rule(B, obs(G, "Example Hotel", where, G0), obs(G, "Example Restaurant", where, G1)), "R9")
for policy in (B, ABC):
    for order in itertools.permutations(("Example Hotel", "Example", "Example Restaurant")):
        rows, _ = decisions(policy, *[obs((G, O, Y)[i], name, where, (G0, Gn, G1)[i]) for i, name in enumerate(order)])
        place = dict(zip(order, (p for _, p in rows)))
        check(f"BT38b {policy.name}: {order}", place["Example Hotel"] != place["Example Restaurant"], True)
check("B on: names that are exactly equal stay equal", last_rule(B, obs(G, "Example Hotel Restaurant", where, G0),
                                                              obs(O, "Example Hotel Restaurant", where, G1)), "R5")

# ---------- off by default ----------
check("every candidate rule is off by default", [getattr(DEFAULT_POLICY, f) for f in (*RULE_A, *RULE_B, *RULE_C)], [False] * 5)

print(f"Candidate rule checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
