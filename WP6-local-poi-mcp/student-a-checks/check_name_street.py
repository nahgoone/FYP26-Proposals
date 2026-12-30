"""Checks for the three proposed relaxation switches:
street_word_swaps (W), name_filler_words (N1) and name_branch_tag (N2).

Invented cases only. With every switch OFF the answers must be Part A as written;
with a switch ON only the intended cases change, and part-vs-whole names
(G8) and two different branches never become the same name.
No network, no files written.
"""
import sys

import harness  # noqa: F401  (puts codebase/ on the import path)
from harness import MemoryStore as PilotStore, RunSettings, apply, build_record, clean_observation, decide
from src.resolution.staged.cleaning import clean_name, parse_address
from src.resolution.staged.evidence import compare_name

OFF = RunSettings(name="off")
W = RunSettings(name="W", street_word_swaps=True)
N1 = RunSettings(name="N1", name_filler_words=True)
N2 = RunSettings(name="N2", name_branch_tag=True)
N = RunSettings(name="N", name_filler_words=True, name_branch_tag=True)

ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


# ---------- W: street words ----------
def street(addr, on):
    return parse_address(addr, "SG", on)["street"]


for a, b in (("51 E Example Rd, Singapore 100051", "51 East Example Road"),
             ("34 Example W, #01-93", "34 Example West"),
             ("500 Jln Example, Singapore 100500", "500 Jalan Example"),
             ("5 Upp Example St", "5 Upper Example Street"),
             ("9 Example Dr", "9 Example Drive"),
             ("2 Lor 1 Example", "2 Lorong 1 Example")):
    check(f"W off: '{a}' vs '{b}' differ", street(a, False) == street(b, False), False)
    check(f"W on: '{a}' vs '{b}' equal", street(a, True), street(b, True))
p = parse_address("1 Example Road, North Wing, Singapore 123456", "SG", True)
check("W on: 'North Wing' still read as a building designator", p["designator"], "north wing")
p = parse_address("1 Example Road, #02-15, Singapore 123456", "SG", True)
check("W on: unit unchanged", p["unit"], "02-15")
check("W on: house number unchanged", p["house_number"], "1")
check("W on: Part A swaps still apply", street("1 Example Road", True), "example rd")
check("W off: same result as Part A (road->rd only)", street("9 East Example Road", False), "east example rd")


# ---------- N1 / N2: names ----------
def state(a, b, settings):
    return compare_name(clean_name(a), clean_name(b), settings)[0]


cases = [
    # (name a, name b, OFF, N1 only, N2 only, N1+N2)
    ("Lumora Singapore", "Lumora", "DIFFERENT", "CORE_EQUIVALENT", "DIFFERENT", "CORE_EQUIVALENT"),
    ("nexa Orchard Singapore by IHG", "nexa Orchard Singapore", "DIFFERENT", "CORE_EQUIVALENT", "DIFFERENT", "CORE_EQUIVALENT"),
    ("Velar Hotel Singapore", "Velar", "DIFFERENT", "CORE_EQUIVALENT", "DIFFERENT", "CORE_EQUIVALENT"),
    ("Hôtelia The Crest Singapore", "Hotelia The Crest", "DIFFERENT", "CORE_EQUIVALENT", "DIFFERENT", "CORE_EQUIVALENT"),
    ("NOVA Singapore Parkgate by Shangri-La", "Hotel Nova (Parkgate)", "DIFFERENT", "CORE_EQUIVALENT", "DIFFERENT", "CORE_EQUIVALENT"),
    ("Kai Lam Kee Restaurant", "Kai Lam Kee", "DIFFERENT", "CORE_EQUIVALENT", "DIFFERENT", "CORE_EQUIVALENT"),
    ("Example Toast House (East Mall)", "Example Toast House", "DIFFERENT", "DIFFERENT", "BRANCH_EQUIVALENT", "BRANCH_EQUIVALENT"),
    ("Kai Lam Kee @ River Side", "Kai Lam Kee", "DIFFERENT", "DIFFERENT", "BRANCH_EQUIVALENT", "BRANCH_EQUIVALENT"),
    ("Example Pork Soup (Example Airport)", "Example Pork Soup", "DIFFERENT", "DIFFERENT", "BRANCH_EQUIVALENT", "BRANCH_EQUIVALENT"),
    # Must stay DIFFERENT whatever the switches (part vs whole, G8; different branches; text after a tag)
    ("Example Toast House (East Mall)", "Example Toast House (West Mall)", "DIFFERENT", "DIFFERENT", "DIFFERENT", "DIFFERENT"),
    ("Bird Garden Pick Up Drop Off", "Bird Garden", "DIFFERENT", "DIFFERENT", "DIFFERENT", "DIFFERENT"),
    ("Glass Dome, Gardens by the River", "Gardens by the River", "DIFFERENT", "DIFFERENT", "DIFFERENT", "DIFFERENT"),
    ("Satay Street @ Example Market", "Example Market", "DIFFERENT", "DIFFERENT", "DIFFERENT", "DIFFERENT"),
    ("Rain Bowl - Example Bay Resort", "Example Bay Resort", "DIFFERENT", "DIFFERENT", "DIFFERENT", "DIFFERENT"),
    ("Example Pork Soup Example Point", "Example Pork Soup", "DIFFERENT", "DIFFERENT", "DIFFERENT", "DIFFERENT"),
    ("Example Food Centre", "Example Food Center", "DIFFERENT", "DIFFERENT", "DIFFERENT", "DIFFERENT"),
    # Unchanged states
    ("Example Grand Singapore Orchard", "Example Grand Singapore Orchard", "EXACT_NORMALIZED", "EXACT_NORMALIZED", "EXACT_NORMALIZED", "EXACT_NORMALIZED"),
    ("Riverside RendezVous Hotel", "Riverside Rendezvous Hotel", "EXACT_NORMALIZED", "EXACT_NORMALIZED", "EXACT_NORMALIZED", "EXACT_NORMALIZED"),
]
for a, b, s_off, s_n1, s_n2, s_n in cases:
    for settings, want in ((OFF, s_off), (N1, s_n1), (N2, s_n2), (N, s_n)):
        check(f"{settings.name}: '{a}' vs '{b}'", state(a, b, settings), want)
        check(f"{settings.name}: '{b}' vs '{a}' (either order)", state(b, a, settings), want)
check("'Gardens by the River' keeps 'by' (core key)", clean_name("Gardens by the River")["core_key"], "gardens by the river")
check("'Shangri-La' is not a branch tag (no spaces around '-')", clean_name("NOVA by Shangri-La")["branch_token_key"], None)


# ---------- end to end: the switch decides the outcome, other rules still apply ----------
G, O = "serpapi-google-maps", "openstreetmap"
n = 0


def obs(pid, rid, name, address, point):
    global n
    n += 1
    return {"observation_id": f"obs-{n}", "rank": 1, "provider_id": pid, "provider_record_id": rid,
            "observed_at": "2026-12-17T00:00:00Z", "name": name, "address": address,
            "coordinates": {"latitude": point[0], "longitude": point[1]},
            "phone": None, "url": None, "categories": []}


def process(store, o, settings):
    inc = clean_observation(o, "hotel", "b", settings, declared_country="SG")
    result = decide(inc, store, settings)
    rec = build_record(inc, result, settings)
    return rec, apply(store, inc, result, rec)


HERE, NEAR = (1.3000, 103.8000), (1.3001, 103.8001)      # about 16 m apart
for settings, want in ((OFF, "AMBIGUOUS"), (N1, "MATCH"), (N, "MATCH")):
    s = PilotStore()
    process(s, obs(G, "g1", "Example Hotel Singapore", "80 Example Rd, Singapore 189560", HERE), settings)
    rec, _ = process(s, obs(O, "o1", "Example Hotel", "80 Example Road", NEAR), settings)
    check(f"E2E {settings.name}: 'Example Hotel Singapore' then 'Example Hotel', same address", rec["outcome"], want)
for settings, want in ((OFF, "AMBIGUOUS"), (W, "MATCH")):
    s = PilotStore()
    process(s, obs(G, "g2", "Example Laksa", "51 E Example Rd, Singapore 100051", HERE), settings)
    rec, _ = process(s, obs("serpapi-yelp", "y2", "Example Laksa", "51 East Example Road", NEAR), settings)
    check(f"E2E {settings.name}: same name, 'E Example Rd' then 'East Example Road'", rec["outcome"], want)
# The unit safeguard (G3) still applies with every switch on
ALL = RunSettings(name="all", street_word_swaps=True, name_filler_words=True, name_branch_tag=True)
s = PilotStore()
process(s, obs(G, "g3", "Example Stall (Example Centre)", "1 Example St, #01-10, Singapore 069184", HERE), ALL)
rec, _ = process(s, obs("serpapi-yelp", "y3", "Example Stall", "1 Example Street", NEAR), ALL)
check("E2E all on: branch name equal but the unit is only on one side -> still not MATCH (G3)", rec["outcome"] != "MATCH", True)
# Two different branches at different addresses are never joined
s = PilotStore()
process(s, obs(G, "g4", "Example Toast (Mall A)", "200 Example St, Singapore 188021", HERE), ALL)
rec, _ = process(s, obs(G, "g5", "Example Toast (Mall B)", "261 Example St, Singapore 189876", NEAR), ALL)
check("E2E all on: two different branch tags -> not MATCH", rec["outcome"] != "MATCH", True)

print(f"Name and street switch checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
