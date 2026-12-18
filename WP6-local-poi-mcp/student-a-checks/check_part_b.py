"""The Part B test plan, end to end, on the staged resolver.
Each case builds the starting store exactly as Part B says (seeded directly,
so earlier decisions cannot change it), runs the incoming record(s) through
decide -> decision record -> store update, and compares with Part B's expected
answer. Singapore context is declared in each fixture (Part B, B.7).
Invented records only; no network; nothing written.
Run from the repository root: python student-a-checks/check_part_b.py
"""
import sys, json, copy, itertools
import harness
from harness import (BatchRejected, MAIN, RunSettings, apply, build_record, clean_observation, decide,
                     input_checks, report_tags, run)
PilotStore = harness.MemoryStore

G0, G1, Gn = (1.300000, 103.8), (1.300100, 103.8), (1.300050, 103.8)
Gmid, Gfar, Gz = (1.313500, 103.8), (1.350000, 103.8), (1.302250, 103.8)
G, O, Y = "serpapi-google-maps", "openstreetmap", "serpapi-yelp"
M = 6_371_000 * 3.141592653589793 / 180
T2 = RunSettings(name="T2", t2_phone_rule=True)
T4 = RunSettings(name="T4", t4_large_places=True)
PD = RunSettings(name="C", possible_duplicate_rule=True)
results = []
n = 0

def obs(provider, rid, name, address=None, point=None, phone=None, url=None, cats=None, **extra):
    global n
    n += 1
    o = {"observation_id": f"obs-{n}", "rank": 1, "provider_id": provider, "provider_record_id": rid,
         "observed_at": "2026-12-13T00:00:00Z", "name": name, "address": address,
         "coordinates": None if point is None else {"latitude": point[0], "longitude": point[1]},
         "phone": phone, "url": url, "categories": cats or []}
    o.update(extra)
    return o

def seed(s, o, domain="restaurant", status="normal"):
    """Put a place into the starting store exactly as the fixture says."""
    p = s.new_place(clean_observation(o, domain, "seed", MAIN, "SG"), "SEED", status=status)
    return p

def go(s, o, settings=MAIN, domain="restaurant", batch="b"):
    inc = clean_observation(o, domain, batch, settings, "SG")
    res = decide(inc, s, settings)
    rec = build_record(inc, res, settings)
    com = apply(s, inc, res, rec)
    return rec, com, res

def box(rec, poi):
    return next(e for e in rec["candidate_evidence"] if e["candidate_poi_id"] == poi)

def record(case, expected, actual, ok, note=""):
    results.append({"case": case, "expected": expected, "actual": actual,
                    "result": "PASS" if ok else "FAIL", "note": note})

# ---- TC1 ----------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "G42", "Example Hotel", "1 Example Road", G0, cats=["Hotel"]), "hotel")
src, seen = len(s.sources), len(s.seen_in)
r, c, _ = go(s, obs(G, "G42", "Example Hotel", "1 Example Road", G0, cats=["Hotel"], rank=5), domain="hotel")
act = f"{r['rule_id']} {r['outcome']} {r['selected_poi_id']==p}; sources +{len(s.sources)-src}, seen-in +{len(s.seen_in)-seen}; rank kept {s.seen_in[0]['rank']==1}"
record("TC1", "R1 MATCH poi_042; sources +0, seen-in +1; rank kept", act,
       r["rule_id"] == "R1" and len(s.sources) == src and len(s.seen_in) == seen + 1 and s.seen_in[0]["rank"] == 1)

# ---- TC2 (and TC2 'only similar name') -------------------------------------------
def tc2_store():
    s = PilotStore(); p = seed(s, obs(G, "G42", "Example Hotel", "1 Example Road", G0, cats=["Hotel"]), "hotel"); return s, p
s, p = tc2_store(); r, _, _ = go(s, obs(O, "way/42", "Example Hotel", "1 Example Road", G1, cats=["tourism=hotel"]), domain="hotel")
record("TC2", "P0, then R5 MATCH", f"{box(r,p)['accept_rule']}, {r['rule_id']} {r['outcome']}", r["rule_id"] == "R5" and box(r, p)["accept_rule"] == "P0")
s, p = tc2_store(); r, _, _ = go(s, obs(O, "way/43", "Example Hotell", "1 Example Road", G1, cats=["tourism=hotel"]), domain="hotel")
record("TC2 (similar name)", "R8", r["rule_id"], r["rule_id"] == "R8")

# ---- TC3: X3 verified different branch --------------------------------------------
# Part B does not say how the second branch finds the first; here both share the chain's website (B6),
# which "does not prove anything" -- so only the verified relation can rule it out.
for with_rel in (True, False):
    s = PilotStore(); p = seed(s, obs(G, "SB1", "Example Coffee East Mall", url="https://www.example-coffee.sg/", cats=["Cafe"]))
    o = obs(G, "SB2", "Example Coffee West Mall", url="https://www.example-coffee.sg/", cats=["Cafe"])
    if with_rel:
        s.verified_different.add((p, G, "SB2"))
    r, _, _ = go(s, o)
    if with_rel:
        record("TC3", "R9 NEW (ruled out by X3)", f"{r['rule_id']} {r['outcome']} by {list(box(r,p)['ruled_out_by'].values())}",
               r["rule_id"] == "R9" and list(box(r, p)["ruled_out_by"].values()) == ["X3"],
               "fixture: both share the chain website (not stated in Part B)")
    else:
        record("TC3 (no relation)", "never invent branch truth (not R9)", r["rule_id"], r["rule_id"] != "R9")

# ---- TC4 --------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "C1", "Example Cafe", "2 Orchard Turn #01-01", G0, cats=["Cafe"]))
r, _, _ = go(s, obs(O, "n/4", "Example Cafe", "2 Orchard Turn #02-15", G1))
record("TC4", "R7 AMBIGUOUS; unit clash blocks P0", f"{r['rule_id']} conflicts {box(r,p)['conflicts']}",
       r["rule_id"] == "R7" and "UNIT_CONFLICT" in box(r, p)["conflicts"])

# ---- TC5 (T3 and the T2 side test) ------------------------------------------------------
for settings, want in ((MAIN, "R8"), (T2, "R5")):
    s = PilotStore(); p = seed(s, obs(G, "C5", "Example Cafe", "2 Orchard Turn #01-02", G0, phone="+65 6123 4567", cats=["Cafe"]))
    r, _, _ = go(s, obs(Y, "y5", "Example Cafe", phone="+65 6123 4567", cats=["Cafes"]), settings)
    record(f"TC5 ({'T3' if settings is MAIN else 'T2 side test'})",
           "R8 AMBIGUOUS" if settings is MAIN else "MATCH (labelled experiment)",
           f"{r['rule_id']} {r['outcome']}" + (f" accept {box(r,p)['accept_rule']}" if settings is T2 else ""),
           r["rule_id"] == want)

# ---- TC6 --------------------------------------------------------------------------------
s = PilotStore()
a = seed(s, obs(G, "A313", "ABC Cafe", "313 Orchard Road", G0)); b = seed(s, obs(G, "A315", "ABC Cafe", "315 Orchard Road", Gn))
r, _, _ = go(s, obs(O, "n/6", "ABC Cafe", "Orchard Road"))
record("TC6", "R6 AMBIGUOUS; two evidence entries", f"{r['rule_id']}; entries {len(r['candidate_evidence'])}",
       r["rule_id"] == "R6" and len(r["candidate_evidence"]) == 2)

# ---- TC7 --------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "G42", "Example Hotel", "1 Example Road", G0), "hotel")
r, c, _ = go(s, obs(G, "G42", "Example Hotel", "9 Moved Road", Gfar), domain="hotel")
record("TC7", "R1 MATCH; changed details recorded; no move or status change",
       f"{r['rule_id']} drift {r['drift_flags']} status {c['status']}",
       r["rule_id"] == "R1" and r["drift_flags"] and c["status"] == "normal" and c["assigned_poi_id"] == p)

# ---- TC8: trusted alias -> P1 ---------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "H8", "Example Hotel", "1 Example Road", G0, cats=["Hotel"]), "hotel")
s.add_trusted_alias(p, "示例酒店", source="independent verification (fixture)", date="2026-12-01", language="zh")
r, _, _ = go(s, obs(O, "way/8", "示例酒店", "1 Example Road", G1, cats=["tourism=hotel"]), domain="hotel")
record("TC8", "P1, then R5 MATCH; alias source kept",
       f"{box(r,p)['accept_rule']}, {r['rule_id']}; alias source kept {bool(s.trusted_aliases[p][0]['source'])}",
       r["rule_id"] == "R5" and box(r, p)["accept_rule"] == "P1")

# ---- TC9: XHS never enters --------------------------------------------------------------------
bad = {"batch_id": "xhs1", "query_context": {"domain": "restaurant"},
       "observations": [obs("xiaohongshu", "note123", "5 hidden cafes", tool_name="xhs.search")]}
try:
    input_checks(bad, {}); code = None
except BatchRejected as e:
    code = e.code
st, dec, com, notes, fails, _ = run([dict(bad, captured_at="1")], MAIN)
record("TC9", "not ingested; no place, source, seen-in", f"{code}; places {len(st.places)}, seen-in {len(st.seen_in)}",
       code == "XHS_NOT_INGESTED" and len(st.places) == 0 and len(st.seen_in) == 0)

# ---- TC10: a WP7 hint never overrides a conflict ----------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "C10", "Example Cafe", "2 Orchard Turn #01-01", G0))
r, _, _ = go(s, obs(O, "n/10", "Example Cafe", "2 Orchard Turn #02-15", G1, extensions={"wp7_link": {"same_place_as": "C10"}}))
record("TC10", "R7 AMBIGUOUS", r["rule_id"], r["rule_id"] == "R7", "hint carried in extensions; the resolver ignores it")

# ---- TC11 --------------------------------------------------------------------------------------
s = PilotStore(); seed(s, obs(G, "H", "Example Hotel", "1 Example Road", G0), "hotel")
before = (len(s.places), len(s.sources), len(s.seen_in))
r, _, _ = go(s, obs(O, "node/900", "Example Museum", "50 New Road", Gfar, cats=["tourism=museum"]), domain="attraction")
record("TC11", "R4 NEW; place, source, seen-in +1 each",
       f"{r['rule_id']}; +{len(s.places)-before[0]}/+{len(s.sources)-before[1]}/+{len(s.seen_in)-before[2]}",
       r["rule_id"] == "R4" and (len(s.places) - before[0], len(s.sources) - before[1], len(s.seen_in) - before[2]) == (1, 1, 1))

# ---- TC12 -----------------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "H12", "Example Hotel", "1 Example Road #01-01", G0, url="https://www.examplehotels.com/sg"), "hotel")
r, _, _ = go(s, obs(O, "w/12", "Example Hotel", "1 Example Road #02-15", G1, url="https://www.examplehotels.com/sg/rooms"), domain="hotel")
ev = box(r, p)["bundles"][0]["evidence"]
record("TC12", "R7; shared website does not cancel a clash", f"{r['rule_id']}; website {ev['website']}",
       r["rule_id"] == "R7" and ev["website"] == "SAME_BUSINESS_DOMAIN")

# ---- TC13 ----------------------------------------------------------------------------------------
s = PilotStore()
p1 = seed(s, obs(G, "G1234", "Example Hotel", "1 Example Road", G0, cats=["Hotel"]), "hotel")
p2 = seed(s, obs(G, "G2000", "Joe's Cafe", "1 Example Road", Gn, cats=["Cafe"]))
r, _, _ = go(s, obs(O, "way/13", "Example Hotel", "1 Example Road", G1, cats=["tourism=hotel"]), domain="hotel")
record("TC13", "R5 MATCH poi_1234; Joe's Cafe STILL_POSSIBLE", f"{r['rule_id']} {r['selected_poi_id']==p1}; cafe {box(r,p2)['box']}",
       r["rule_id"] == "R5" and r["selected_poi_id"] == p1 and box(r, p2)["box"] == "STILL_POSSIBLE")

# ---- TC14 ----------------------------------------------------------------------------------------
s = PilotStore()
pa = seed(s, obs(G, "A", "Example Cafe", "2 Orchard Turn #02-15", G0)); pb = seed(s, obs(G, "B", "Example Cafe", "2 Orchard Turn #01-01", Gn))
r, _, _ = go(s, obs(O, "n/14", "Example Cafe", "2 Orchard Turn #02-15", G1))
record("TC14", "R5 MATCH poi_A; poi_B not a rival", f"{r['rule_id']} {r['selected_poi_id']==pa}; poi_B {box(r,pb)['box']}",
       r["rule_id"] == "R5" and r["selected_poi_id"] == pa and box(r, pb)["box"] != "RIVAL")

# ---- TC15 ----------------------------------------------------------------------------------------
s = PilotStore()
pa = seed(s, obs(G, "A", "Example Cafe", "1 Example Road", G0)); pc = seed(s, obs(G, "C", "Example Cafe", "9 Other Road", Gmid))
r, _, _ = go(s, obs(O, "n/15", "Example Cafe", "1 Example Road", G1))
record("TC15", "R5 MATCH poi_A; poi_C found by name, not a rival",
       f"{r['rule_id']}; poi_C reasons {r['candidate_reasons'].get(pc)} box {box(r,pc)['box']}",
       r["rule_id"] == "R5" and r["selected_poi_id"] == pa and r["candidate_reasons"].get(pc) == ["name"] and box(r, pc)["box"] != "RIVAL")

# ---- TC16 ----------------------------------------------------------------------------------------
s = PilotStore()
pa = seed(s, obs(G, "A", "Example Cafe", "2 Orchard Turn", G0)); pb = seed(s, obs(G, "B", "Example Cafe", "2 Orchard Turn", Gn))
r, _, _ = go(s, obs(O, "n/16", "Example Cafe", "2 Orchard Turn", G1))
record("TC16", "R6; G2 unit_required; both still possible",
       f"{r['rule_id']}; boxes {box(r,pa)['box']}/{box(r,pb)['box']}; G3 {box(r,pa)['failed_safeguards']}",
       r["rule_id"] == "R6" and box(r, pa)["box"] == box(r, pb)["box"] == "STILL_POSSIBLE" and "G3" in box(r, pa)["failed_safeguards"])

# ---- TC17 / TC18 -------------------------------------------------------------------------------------
s, p = tc2_store()
for i in range(99):
    seed(s, obs(G, f"o{i}", f"Other Place {i}", None, (G1[0] + (200 + 140 * i / 98) / M, G1[1])))
seed(s, obs(G, "o99", "Other Place 99", None, (G1[0] + 400 / M, G1[1])))
r, _, _ = go(s, obs(O, "way/17", "Example Hotel", "1 Example Road", G1, cats=["tourism=hotel"]), domain="hotel")
record("TC17", "cut off but complete enough; R5 MATCH",
       f"cut {r['search']['cut_off']} complete {r['search']['complete_enough']} last {round(r['search']['last_location_distance_m'])} m; {r['rule_id']}",
       r["search"]["cut_off"] and r["search"]["complete_enough"] and r["rule_id"] == "R5")
s = PilotStore()
for i in range(101):
    seed(s, obs(G, f"q{i}", f"Shop {i}", None, (G1[0] + 0.5 * i / M, G1[1])))
r, _, _ = go(s, obs(O, "way/18", "Example Hotel", None, G1), domain="hotel")
record("TC18", "R3 AMBIGUOUS", r["rule_id"], r["rule_id"] == "R3")

# ---- TC19 ---------------------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "Google_H42", "Example Hotel", "1 Example Road", G0, cats=["Hotel"]), "hotel")
r, _, res = go(s, obs(G, "Google_H99", "Example Hotel", "1 Example Road", G1, cats=["Hotel"]), domain="hotel")
record("TC19", "R5 MATCH, flag SAME_PROVIDER_DUPLICATE_LISTING", f"{r['rule_id']} {r['flags']}",
       r["rule_id"] == "R5" and "SAME_PROVIDER_DUPLICATE_LISTING" in r["flags"])

# ---- TC20 ---------------------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "T", "Example Cafe", "3 Example Boulevard Tower 1", G0))
r, _, _ = go(s, obs(O, "n/20", "Example Cafe", "3 Example Boulevard Tower 2", G1))
record("TC20", "DIFFERENT_BUILDING; R7", f"{r['rule_id']} {box(r,p)['conflicts']}", r["rule_id"] == "R7" and "DIFFERENT_BUILDING" in box(r, p)["conflicts"])

# ---- TC21 ---------------------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(O, "way/GB", "Gardens by the River", None, G0, cats=["leisure=garden"]), "attraction")
r, _, _ = go(s, obs(O, "way/FD", "Glass Dome, Gardens by the River", None, G1), domain="attraction")
record("TC21", "NAME_CONTAINMENT; R8; never MATCH", f"{r['rule_id']} {r['flags']}", r["rule_id"] == "R8" and r["flags"] == ["NAME_CONTAINMENT"])

# ---- TC22 ---------------------------------------------------------------------------------------------
s = PilotStore(); seed(s, obs(G, "A", "Example Hotel", None, G0), "hotel")
r, _, _ = go(s, obs(O, "node/22", "Example Hotel", None, Gfar), domain="hotel")
record("TC22", "R4 NEW (name search does not return poi_A)", r["rule_id"], r["rule_id"] == "R4")

# ---- TC23 ---------------------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "H23", "Example Hotel", "1 Example Road, Singapore", G0, cats=["Hotel"]), "hotel")
r, _, _ = go(s, obs(O, "way/23", "Example Hotel", "1 Example Road Singapore", G1, cats=["tourism=hotel"]), domain="hotel")
record("TC23", "P0 passes; R5 MATCH", r["rule_id"], r["rule_id"] == "R5")

# ---- TC24 a / b ---------------------------------------------------------------------------------------
def tc24():
    s = PilotStore(); p = seed(s, obs(G, "M24", "Example Cafe", "2 Orchard Turn, #B4-62 Example Mall, Singapore 238801", G0, cats=["Cafe"])); return s, p
s, p = tc24(); r, _, _ = go(s, obs(O, "way/24", "Example Cafe", "2 Orchard Turn Singapore", G1))
record("TC24a", "R8 with UNIT_UNRESOLVED (G3)", f"{r['rule_id']} {box(r,p)['failed_safeguards']}", r["rule_id"] == "R8" and "G3" in box(r, p)["failed_safeguards"])
s, p = tc24(); r, _, _ = go(s, obs(G, "M24b", "Example Cafe", "2 Orchard Turn, #B4-62 Example Mall, Singapore 238801", G1, cats=["Cafe"]))
record("TC24b", "R5 MATCH, flag SAME_PROVIDER_DUPLICATE_LISTING", f"{r['rule_id']} {r['flags']}", r["rule_id"] == "R5" and "SAME_PROVIDER_DUPLICATE_LISTING" in r["flags"])

# ---- TC25 / TC26 ----------------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "R10", "Example Cafe", "10 Example Road", G0, cats=["Cafe"]))
r, _, _ = go(s, obs(O, "n/25", "Example Cafe", "10-12 Example Road", G1))
record("TC25", "R8 AMBIGUOUS; not a clash", f"{r['rule_id']} conflicts {box(r,p)['conflicts']}", r["rule_id"] == "R8" and not box(r, p)["conflicts"])
s = PilotStore(); p = seed(s, obs(G, "P5", "Example Cafe", "8 Example Street", G0, cats=["Cafe"]))
r, _, _ = go(s, obs(O, "n/26", "Example Cafe", "8 Example Street, Podium", G1))
record("TC26", "R5 MATCH", r["rule_id"], r["rule_id"] == "R5")

# ---- TC27 / TC28 -----------------------------------------------------------------------------------------
s = PilotStore(); seed(s, obs(G, "P1234", "Example Cafe", "2 Orchard Turn #02-15 Singapore 238801", G0, cats=["Cafe"]))
for i in range(100):
    seed(s, obs(G, f"pc{i}", f"Shop {i}", f"{100 + i} Street {i} Singapore 238801"))
r, _, _ = go(s, obs(O, "n/27", "Example Cafe", "2 Orchard Turn #02-15 Singapore 238801", G1))
record("TC27", "R3 AMBIGUOUS", r["rule_id"], r["rule_id"] == "R3")
s = PilotStore(); p = seed(s, obs(G, "P1234", "Example Cafe", "2 Orchard Turn #02-15", G0))
for i in range(100):
    seed(s, obs(G, f"u{i}", f"Shop {i}", f"2 Orchard Turn #03-{i + 1:02d}"))
r, _, _ = go(s, obs(O, "n/28", "Example Cafe", "2 Orchard Turn #02-15", G1))
record("TC28a", "complete enough; R5 MATCH", f"cut {r['search']['cut_off']} complete {r['search']['complete_enough']}; {r['rule_id']}",
       r["search"]["cut_off"] and r["rule_id"] == "R5")
s = PilotStore()
for i in range(101):
    seed(s, obs(G, f"v{i}", f"Shop {i}", "2 Orchard Turn #02-15"))
r, _, _ = go(s, obs(O, "n/28b", "Example Cafe", "2 Orchard Turn #02-15", G1))
record("TC28b", "R3 AMBIGUOUS", r["rule_id"], r["rule_id"] == "R3")

# ---- TC29 (one batch, two observations) -------------------------------------------------------------------
b = {"batch_id": "b29", "captured_at": "1", "query_context": {"domain": "restaurant"},
     "observations": [obs(G, "GH42", "Example Cafe", "1 Example Road", G0), obs(G, "GH42", "Example Cafe", "1 Example Road", G0)]}
st, dec, com, notes, fails, _ = run([b], MAIN)
record("TC29", "obs-a R4, obs-b R1; 1 place, 1 source, 2 seen-in; commits",
       f"{[d['rule_id'] for d in dec]}; {len(st.places)}/{len(st.sources)}/{len(st.seen_in)}; failures {fails}",
       [d["rule_id"] for d in dec] == ["R4", "R1"] and (len(st.places), len(st.sources), len(st.seen_in)) == (1, 1, 2) and not fails)

# ---- TC30 (Yelp with no record ID, twice) --------------------------------------------------------------------
s = PilotStore(); pg = seed(s, obs(G, "G30", "Example Cafe", "2 Orchard Turn #01-02", G0, phone="+65 6123 4567"))
r1, c1, _ = go(s, obs(Y, None, "Example Cafe", phone="+65 6123 4567"))
r2, c2, _ = go(s, obs(Y, None, "Example Cafe", phone="+65 6123 4567"))
record("TC30", "batch 1 R8 (U1); batch 2 R6 with poi_G and U1 (U2); unresolved places grow",
       f"{r1['rule_id']}, {r2['rule_id']} candidates {sorted(r2['candidate_poi_ids'])==sorted([pg, c1['assigned_poi_id']])}; unresolved {sum(1 for x in s.places.values() if x['status']=='unresolved')}",
       r1["rule_id"] == "R8" and r2["rule_id"] == "R6" and sorted(r2["candidate_poi_ids"]) == sorted([pg, c1["assigned_poi_id"]])
       and c1["assigned_poi_id"] != c2["assigned_poi_id"])

# ---- TC31 ------------------------------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "H31", "Example Hotel", "1 Example Road", G0, cats=["Hotel"]), "hotel")
r, _, _ = go(s, obs(G, "R31", "Example Hotel", "1 Example Road", G1, cats=["Restaurant"]), domain="restaurant")
record("TC31", "category UNDETERMINED; R5 MATCH (cross-domain group)",
       f"{r['rule_id']}; category {box(r,p)['bundles'][0]['evidence']['category']}",
       r["rule_id"] == "R5" and box(r, p)["bundles"][0]["evidence"]["category"] == "UNDETERMINED")

# ---- TC32 (T4 side test): as written (Google 'Zoo') and with OSM labels ----------------------------------------
for label, stored_provider, words in (("as written: stored Google 'Zoo'", G, ["Zoo"]), ("OSM labels", O, ["tourism=zoo"])):
    for settings, want in ((MAIN, "R8"), (T4, "R5")):
        s = PilotStore(); p = seed(s, obs(stored_provider, "Z", "Example Zoo", "80 Zoo Road", G0, cats=words), "attraction")
        r, _, _ = go(s, obs(O, "way/32", "Example Zoo", "80 Zoo Road", Gz, cats=["tourism=zoo"]), settings, "attraction")
        record(f"TC32a {('T3' if settings is MAIN else 'T4')} ({label})", f"{want}", r["rule_id"], r["rule_id"] == want,
               "Part A 7.3 has no Google 'Zoo' row, so the stored label is UNMAPPED and T4 cannot apply" if (stored_provider == G and settings is T4) else "")
s = PilotStore(); p = seed(s, obs(O, "Z", "Example Zoo", "80 Zoo Road", G0, cats=["tourism=zoo"]), "attraction")
r, _, _ = go(s, obs(O, "way/32b", "Example Zoo", "80 Zoo Road", Gz, cats=["tourism=yes"]), T4, "attraction")
record("TC32b T4 (incoming UNMAPPED)", "R8", r["rule_id"], r["rule_id"] == "R8")

# ---- PD01 / PD02 (draft rule; default vs on) ----------------------------------------------------------------------
for settings, want in ((MAIN, "R6"), (PD, "R5")):
    s = PilotStore(); px = seed(s, obs(G, "X", "Example Cafe", "2 Orchard Turn #02-15", G0))
    r1, c1, _ = go(s, obs(O, "n/U", "Example Cafe", "2 Orchard Turn Singapore", G1), settings)
    r2, _, res = go(s, obs(G, "X2", "Example Cafe", "2 Orchard Turn #02-15", Gn), settings)
    record(f"PD01 ({'default' if settings is MAIN else 'draft on'})",
           "step 1 R8 (U); step 2 " + ("R6 (U a rival)" if settings is MAIN else "R5 MATCH poi_X, flag SAME_PROVIDER_DUPLICATE_LISTING, own group"),
           f"{r1['rule_id']}, {r2['rule_id']} {r2['flags']} {report_tags(res, r2) if r2['rule_id']=='R5' else ''}",
           r1["rule_id"] == "R8" and r2["rule_id"] == want and
           (settings is MAIN or ("SAME_PROVIDER_DUPLICATE_LISTING" in r2["flags"] and "MATCH_PAST_POSSIBLE_DUPLICATE" in report_tags(res, r2))))
s = PilotStore(); px = seed(s, obs(G, "X", "Example Cafe", "2 Orchard Turn #02-15", G0))
go(s, obs(O, "n/U", "Example Cafe", "2 Orchard Turn Singapore", G1), PD)
seed(s, obs(O, "n/Z2", "Example Cafe", "2 Orchard Turn", Gn))
r, _, _ = go(s, obs(G, "X2", "Example Cafe", "2 Orchard Turn #02-15", Gn), PD)
record("PD02 (draft on)", "R6 AMBIGUOUS (poi_Z2 a real rival)", r["rule_id"], r["rule_id"] == "R6")

# ---- SY01 / SY02 (synthetic) ------------------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "N1", "Example Noodles", "3 Example Road", G0, cats=["Restaurant"]))
r, _, _ = go(s, obs(O, "way/77", "Example Noodles", "3 Example Road Singapore", G1), domain="restaurant")
record("SY01", "R5 MATCH (as TC2)", r["rule_id"], r["rule_id"] == "R5")
s = PilotStore(); p = seed(s, obs(G, "H1", "Example Hotel", "1 Example Road", G0, phone="+65 6123 4567", cats=["Hotel"]), "hotel")
r, _, _ = go(s, obs(Y, "yh1", "Example Hotel", phone="+65 6123 4567"), domain="hotel")
record("SY02", "R8 AMBIGUOUS (as 12.12)", r["rule_id"], r["rule_id"] == "R8")

# ---- B.7 one-change tests CT01-CT10 ---------------------------------------------------------------------------------
def b7(change=None, stored_cats=("Cafe",), stored_provider=G):
    s = PilotStore()
    p = seed(s, obs(stored_provider, "G42", "Example Cafe", "2 Orchard Turn #02-15 Singapore 238801", G0, cats=list(stored_cats)))
    o = obs(G, "G99", "Example Cafe", "2 Orchard Turn #02-15 Singapore 238801", G1, cats=["Cafe"])
    if change:
        change(o)
    r, _, _ = go(s, o)
    return r, p
r, p = b7(); record("B.7 base", "P0, then R5 MATCH", r["rule_id"], r["rule_id"] == "R5")
r, p = b7(lambda o: o.update(name="EXAMPLE CAFE ")); record("CT01", "R5 MATCH", r["rule_id"], r["rule_id"] == "R5")
r1, _ = b7()
def reorder(o):
    items = list(o.items()); o.clear(); o.update(dict(reversed(items)))
r2, _ = b7(reorder)
strip = lambda r: json.dumps({k: v for k, v in r.items() if k not in ("observation_ref",)}, sort_keys=True)
record("CT02", "same states and answer", "identical" if strip(r1) == strip(r2) else "different", strip(r1) == strip(r2))
r, p = b7(lambda o: o.update(address="2 Orchard Turn Singapore 238801"))
record("CT03", "R8 with UNIT_UNRESOLVED; not a clash", f"{r['rule_id']} {box(r,p)['failed_safeguards']} conflicts {box(r,p)['conflicts']}",
       r["rule_id"] == "R8" and "G3" in box(r, p)["failed_safeguards"] and not box(r, p)["conflicts"])
r, p = b7(lambda o: o.update(coordinates=None))
record("CT04", "distance MISSING not FAR; R8", f"{r['rule_id']} {box(r,p)['bundles'][0]['evidence']['spatial']}",
       r["rule_id"] == "R8" and box(r, p)["bundles"][0]["evidence"]["spatial"] == "MISSING")
r, p = b7(lambda o: o.update(name="Example Cfae"))
record("CT05", "found by address and location; R8", f"{r['rule_id']} reasons {r['candidate_reasons'][p]}",
       r["rule_id"] == "R8" and "name" not in r["candidate_reasons"][p])
r, p = b7(lambda o: o.update(provider_id=O, provider_record_id="way/6", categories=["tourism=attraction"]),
          stored_cats=("tourism=museum",), stored_provider=O)
record("CT06", "COMPATIBLE; R5 MATCH", f"{r['rule_id']} {box(r,p)['bundles'][0]['evidence']['category']}",
       r["rule_id"] == "R5" and box(r, p)["bundles"][0]["evidence"]["category"] == "COMPATIBLE")
r, p = b7(lambda o: o.update(categories=["Coffee shop"]))
record("CT07", "UNMAPPED; R5 MATCH", f"{r['rule_id']} {box(r,p)['bundles'][0]['evidence']['category']}",
       r["rule_id"] == "R5" and box(r, p)["bundles"][0]["evidence"]["category"] == "UNMAPPED")
r, p = b7(lambda o: o.update(url="https://www.yelp.com/biz/example-cafe-singapore"))
record("CT08", "website search not used; R5 MATCH", f"{r['rule_id']} website skipped {'website' in r['search']['skipped']}",
       r["rule_id"] == "R5" and "website" in r["search"]["skipped"])
r, p = b7(lambda o: o.update(address="2 Orchard Turn #01-01 Singapore 238801"))
record("CT09", "UNIT_CONFLICT; R7", f"{r['rule_id']} {box(r,p)['conflicts']}", r["rule_id"] == "R7" and "UNIT_CONFLICT" in box(r, p)["conflicts"])
r, p = b7(lambda o: o.update(address="2 Orchard Turn #02-15/16 Singapore 238801"))
record("CT10", "unit unresolved; R8", f"{r['rule_id']} unit {box(r,p)['bundles'][0]['evidence']['unit']}",
       r["rule_id"] == "R8" and box(r, p)["bundles"][0]["evidence"]["unit"] == "UNKNOWN")

# ---- B.9 resolver-side items ------------------------------------------------------------------------------------------
s = PilotStore(); p = seed(s, obs(G, "C", "Example Cafe", "1 Example Road", G0))
r, _, _ = go(s, obs(O, "n/cat", "Example Cafe", "1 Example Road", G1, cats=[]))
record("B.9 missing category", "no clash; R5", r["rule_id"], r["rule_id"] == "R5")
# Mixed bundles: one source has the name but no address; another has the address under another name.
s = PilotStore(); p = seed(s, obs(G, "C1", "Example Cafe", None, G0))
s.attach(clean_observation(obs(O, "n/C2", "Other Name", "1 Example Road", G0), "restaurant", "seed", MAIN, "SG"), p)
r, _, _ = go(s, obs(G, "C3", "Example Cafe", "1 Example Road", G1))
record("B.9 mixed bundles", "never MATCH from fields of different bundles", r["rule_id"], r["outcome"] != "MATCH")
# Historical version: the old address must not be used once a newer version replaced it.
s = PilotStore(); p = seed(s, obs(G, "C1", "Example Cafe", "1 Example Road", G0))
s.reuse(clean_observation(obs(G, "C1", "Example Cafe", "9 Other Road", Gmid), "restaurant", "seed", MAIN, "SG"), (G, "C1"))
r, _, _ = go(s, obs(O, "n/old", "Example Cafe", "1 Example Road", G1))
record("B.9 historical version", "old version is history: no MATCH on the old address", r["rule_id"], r["outcome"] != "MATCH")
# R0, same batch id with changed content, invalid input, local.* input, failure before commit.
s = PilotStore(); p = seed(s, obs(G, "K", "Example Cafe", "1 Example Road", G0)); s.claims[(G, "K")].add("pilot_poi_9999")
res = decide(clean_observation(obs(G, "K", "Example Cafe", "1 Example Road", G0), "restaurant", "b", MAIN, "SG"), s, MAIN)
record("B.9 duplicate native ID (R0)", "R0 failure", res["rule"], res["rule"] == "R0")
seen = {}; b1 = {"batch_id": "same", "query_context": {"domain": "hotel"}, "observations": [obs(G, "x1", "Example Hotel", "1 A Road", G0)]}
input_checks(b1, seen); b2 = copy.deepcopy(b1); b2["observations"][0]["name"] = "Changed"
try:
    input_checks(b2, seen); code = None
except BatchRejected as e:
    code = e.code
record("B.9 changed content, same batch ID", "rejected", code, code == "BATCH_ID_REUSED_WITH_DIFFERENT_CONTENT")
codes = []
for bad in ({"batch_id": "i1", "query_context": {"domain": "hotel"}, "observations": [obs(G, "x", "Example Hotel", None, (91.0, 0.0))]},
            {"batch_id": "i2", "query_context": {"domain": "hotel"}, "observations": [obs(G, "x", "  ")]},
            {"batch_id": "i3", "query_context": {"domain": "shopping"}, "observations": [obs(G, "x", "Mall")]},
            {"batch_id": "i4", "query_context": {"domain": "hotel"}, "observations": [obs(G, "x", "Example Hotel", tool_name="local.search_local_pois")]}):
    try:
        input_checks(bad, {}); codes.append(None)
    except BatchRejected as e:
        codes.append(e.code)
record("B.9 invalid and local.* input", "all rejected", codes,
       codes == ["INVALID_COORDINATES", "EMPTY_NAME", "INVALID_DOMAIN", "SELF_INGEST_FORBIDDEN"])
good = {"batch_id": "f1", "captured_at": "1", "query_context": {"domain": "hotel"}, "observations": [obs(G, "k1", "Hotel One", "1 A Road", G0)]}
failing = {"batch_id": "f2", "captured_at": "2", "query_context": {"domain": "hotel"},
           "observations": [obs(G, "k2", "Hotel Two", "2 B Road", G1), obs(G, "k3", "Hotel Three", None, (95.0, 0.0))]}
st, dec, com, notes, fails, _ = run([good, failing], MAIN)
record("B.9 failure before commit", "whole batch rolled back; nothing from it kept",
       f"places {len(st.places)}; failures {[f['code'] for f in fails]}", len(st.places) == 1 and len(fails) == 1)

# ---- RB01: six orders, replays ----------------------------------------------------------------------------------------
X = {"batch_id": "X", "query_context": {"domain": "restaurant"}, "observations": [obs(G, "GX", "Example Noodles", "3 Example Road", G0, cats=["Restaurant"])]}
Yb = {"batch_id": "Y", "query_context": {"domain": "restaurant"}, "observations": [obs(O, "way/Y", "Example Noodles", "3 Example Road Singapore", G1)]}
Z = {"batch_id": "Z", "query_context": {"domain": "restaurant"}, "observations": [obs(Y, "yZ", "Example Noodles")]}
ok_all, detail = True, []
for order in itertools.permutations([X, Yb, Z]):
    seq = []
    for i, b in enumerate(order):
        seq += [b, b, b]                       # the batch, then two exact replays
    st, dec, com, notes, fails, _ = run(seq, MAIN)
    owner = {k[1]: v["poi_id"] for k, v in st.sources.items()}
    together = owner["GX"] == owner["way/Y"] and owner["yZ"] not in (owner["GX"],)
    no_extra = len(st.seen_in) == 3 and all(f["result"] == "REPLAY_NO_WRITES" for f in fails) and len(fails) == 6
    ok_all &= together and no_extra
    detail.append("".join(b["batch_id"] for b in order) + ("✓" if together and no_extra else "✗"))
record("RB01", "every order: X+Y one group, Z alone; replays add nothing", " ".join(detail), ok_all)

# ---- Output ---------------------------------------------------------------------------------------------------------------
w = max(len(r["case"]) for r in results)
for r in results:
    print(f"{r['result']:4s} {r['case']:{w}s} | expected: {r['expected']} | actual: {r['actual']}" + (f" | note: {r['note']}" if r["note"] else ""))
passed = sum(r["result"] == "PASS" for r in results)
print(f"\n{passed} of {len(results)} pass")

