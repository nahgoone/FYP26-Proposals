"""Checks for the address reader and the Singapore setting (Match Guide Part A
7.2 and 7.4; Part B: TC35, TC36 and BT01): every row of the guide's address
table, other ways of writing units and house numbers, and what they change in
the matching.

Invented records only; no network; nothing written.
Run from the repository root: python student-a-checks/check_address_reader.py
"""
import sys
import time

from harness import MemoryStore, apply, build_record, clean_observation, decide
from src.resolution.staged import DEFAULT_POLICY, RepeatableIds, StagedResolver
from src.resolution.staged.cleaning import clean_phone, parse_address

ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


PARTS = ("house_number", "street", "unit", "locality", "postcode", "designator")
U, S = "UNPARSED", "singapore"


def read(address):
    """The six parts; UNPARSED where a part is there but cannot be read."""
    a = parse_address(address)
    return tuple(U if a["status"][p] == U else a[p] for p in PARTS)


# ---------- the table "Addresses: one right reading each" (Part A 7.2) ----------
for address, *want in (
        ("2 Orchard Turn #2-15 Singapore 238801", "2", "orchard turn", "02-15", S, "238801", None),
        ("2 Orchard Turn Singapore, 238801", "2", "orchard turn", None, S, "238801", None),
        ("2 Orchard Turn, Unit 02 - 15, S238801", "2", "orchard turn", "02-15", None, "238801", None),
        ("2 Orchard Turn, #B4-62 ION Orchard, Singapore", "2", "orchard turn", "B4-62", S, None, None),
        ("2 Orchard Turn, B1-K18, Singapore", "2", "orchard turn", "B1-K18", S, None, None),
        ("2 Orchard Turn, #01-01/02, Singapore", "2", "orchard turn", U, S, None, None),
        ("2 Orchard Turn, #03-47 / 57, Singapore", "2", "orchard turn", U, S, None, None),
        ("2 Orchard Turn, #01-02,03,04, Singapore", "2", "orchard turn", U, S, None, None),
        ("2 Orchard Turn, #01-45 to 47, Singapore", "2", "orchard turn", U, S, None, None),
        ("2 Orchard Turn, #24, Singapore", "2", "orchard turn", U, S, None, None),
        ("#01-21, 166 Example Road, Singapore 208877", "166", "example rd", "01-21", S, "208877", None),
        ("Blk 51 Old Airport Rd", "51", "old airport rd", None, None, None, None),
        ("12A Example Road", "12a", "example rd", None, None, None, None),
        ("3 - 5 Example Road, Singapore", U, "example rd", None, S, None, None),
        ("6 & 7 Example Road Singapore", U, "example rd", None, S, None, None),
        ("8 Example Street Tower B, Singapore", "8", "example st", None, S, None, "tower b"),
        ("8 Example Street, Tower B, Singapore", "8", "example st", None, S, None, "tower b"),
        ("Singapore 018974", None, None, None, S, "018974", None),
        # the last three are known limits (Part A 15)
        ("No. 11 Example Road, Singapore", None, "no 11 example rd", None, S, None, None),
        ("399, 401 & 403 Example Road", "399", None, None, None, None, None),
        ("2 Orchard Turn, #01-45, 46, Singapore", "2", "orchard turn", "01-45", S, None, None)):
    check(f"table: {address}", read(address), tuple(want))

# ---------- units: one, several, or not readable ----------
for unit, want in (("#02-15", "02-15"), ("02-15", "02-15"), ("02 - 15", "02-15"), ("#B1-05", "B1-05"),
                   ("#LG1-5", "LG1-05"), ("#01-K13", "01-K13"), ("#01-K5", "01-K5"), ("#02-15a", "02-15A"),
                   ("unit 3-7", "03-07"), ("Units #01-21", "01-21"), ("#02-15 - 238801", "02-15"),
                   ("#01-21 & 22", U), ("#01-21 and 22", U), ("#01-21/A", U), ("#01-21 & A", U), ("#01-21-23", U),
                   ("#01-21 #01-22", U), ("#01-21/#01-22", U), ("#01-21 to #01-23", U), ("#01-21,B1-05", U),
                   ("B1-09/64/65", U), ("B1-09,10", U), ("#02-15/A1B", U), ("#01-21 to 22 & 23", U), ("02-15 to 17", U), ("Unit 17", U), ("#", U)):
    got = read(f"2 Orchard Turn, {unit}, Singapore")
    check(f"unit: {unit}", (got[0], got[1], got[2], got[3]), ("2", "orchard turn", want, S))
check("a unit marker is remembered, also when it cannot be read", parse_address("2 Orchard Turn #24")["unit_mentioned"], True)
check("words after a unit are no second unit", read("2 Orchard Turn, #01-45 Toa Example, Singapore")[2], "01-45")
check("an address after an unmarked unit, with no space after the commas",
      parse_address("Example Mall,02-15,16 Example Road")["unit"], "02-15")
check("a unit without a mark in the first piece is not noticed (Part A 15)",
      read("865 Example Road B1-124")[:3], ("865", "example rd b1 124", None))

# ---------- house numbers, building words, localities and postcodes ----------
for address, *want in (
        ("5 to 7 Example Road", U, "example rd", None, None, None, None),
        ("5 and 7 Example Road", U, "example rd", None, None, None, None),
        ("5/7 Example Road", U, "example rd", None, None, None, None),
        ("10-12 Example Road", U, "example rd", None, None, None, None),
        ("Block 51A Example Road", "51a", "example rd", None, None, None, None),
        ("Blk. 51-53 Example Road", U, "example rd", None, None, None, None),
        ("12AB Example Road", U, "example rd", None, None, None, None),
        ("5 Tower Road", "5", "tower rd", None, None, None, None),
        ("8 Example Street North Wing, Singapore", "8", "example st", None, S, None, "north wing"),
        ("8 Example Street Tower A, Tower B, Singapore", "8", "example st", None, S, None, U),
        ("8 Example Street, Podium, Singapore", "8", "example st", None, S, None, None),
        ("Tower B, Singapore", None, "tower b", None, S, None, None),
        ("1 Example Road, Singapore 238801 238801", "1", "example rd", None, S, U, None),
        ("1 Example Road S238801", "1", "example rd s", None, None, "238801", None)):
    check(f"address: {address}", read(address), tuple(want))
check("no address: every part is missing", (read(None), read("  ")), ((None,) * 6, (None,) * 6))
check("leftover text is kept", parse_address("8 Example Street, Podium, Singapore")["leftover"], ["Podium"])
check("the reader has its new version name", parse_address("1 Example Road")["parser_version"], "address-sg-dev-03")

# ---------- very long odd texts are read quickly ----------
started = time.perf_counter()
for odd in ("1-1/" * 2000, "#1-1" + ",1" * 3000, "1 - " * 3000, "unit " * 2000, "1-1" + " & 1" * 3000 + "x",
            "5 and " * 3000, " " * 9000 + "#", "#" * 4000, "a1-a" * 3000):
    parse_address(odd), parse_address(f"2 Orchard Turn, {odd}, Singapore")
check("long odd texts: all read within 5 seconds", time.perf_counter() - started < 5, True)

# ---------- in the matching ----------
G, O = "serpapi-google-maps", "openstreetmap"
G0, G1 = (1.300000, 103.8), (1.300100, 103.8)
n = 0


def obs(provider, rid, name, address, point, phone=None):
    global n
    n += 1
    return {"observation_id": f"obs-{n}", "rank": 1, "provider_id": provider, "provider_record_id": rid,
            "observed_at": "2026-12-18T00:00:00Z", "name": name, "address": address, "phone": phone, "url": None,
            "coordinates": {"latitude": point[0], "longitude": point[1]}, "categories": []}


def second(first, incoming):
    """Stores the first record, then decides the second one."""
    store = MemoryStore()
    for o in (first, incoming):
        inc = clean_observation(o, "restaurant", "b", DEFAULT_POLICY)
        result = decide(inc, store, DEFAULT_POLICY)
        rec = build_record(inc, result, DEFAULT_POLICY)
        apply(store, inc, result, rec)
    return rec


kiosk = obs(G, "K1", "Example Kiosk", "2 Orchard Turn, B1-K18, Singapore 238801", G0)
r = second(kiosk, obs(G, "K2", "Example Kiosk", "2 Orchard Turn, B1-K19, Singapore 238801", G1))
check("TC35a two kiosks are never joined", (r["rule_id"], r["candidate_evidence"][0]["conflicts"]), ("R7", ["UNIT_CONFLICT"]))
r = second(kiosk, obs(G, "K3", "Example Kiosk", "2 Orchard Turn, #B1-K18, Singapore 238801", G1))
check("TC35b the same kiosk, written with #", (r["rule_id"], r["flags"]), ("R5", ["SAME_PROVIDER_DUPLICATE_LISTING"]))
r = second(obs(G, "H1", "Example Hotel", "3 - 5 Example Road, Singapore", G0),
           obs(O, "way/1", "Example Hotel", "5 Example Road Singapore", G1))
check("TC36 several house numbers: not sure, not a clash", (r["rule_id"], r["candidate_evidence"][0]["conflicts"]), ("R8", []))
r = second(obs(G, "T1", "Example Cafe", "8 Example Street Tower B, Singapore", G0),
           obs(O, "way/2", "Example Cafe", "8 Example Street, Tower B, Singapore", G1))
check("a building word with and without a comma is the same", r["rule_id"], "R5")

# ---------- BT01: the country is always Singapore, whatever the batch says ----------
for extensions in ({"country": "SG"}, {}, {"country": "XX"}, None):
    store, resolver = MemoryStore(), StagedResolver(DEFAULT_POLICY, ids=RepeatableIds())
    for i, code in enumerate(("111111", "222222"), 1):
        batch = {"batch_id": f"c{i}", "query_context": {"domain": "restaurant"}, "extensions": extensions,
                 "observations": [obs(G, f"P{i}", "Example Cafe", f"10 Example Road, Singapore {code}",
                                      (G0, G1)[i - 1], phone="6123 4567")]}
        resolution = resolver.resolve_detailed(batch, store)
        store.commit(resolution.overlay)
    last = resolution.outcomes[0]
    check(f"BT01 batch extensions {extensions}", (last.record["rule_id"], last.incoming["address"]["postcode"],
                                                  last.incoming["phone"]["key"]), ("R7", "222222", "+6561234567"))
check("a number with another country's code is not read", clean_phone("+60 3 1234 5678")["status"], "UNKNOWN")

print(f"Address reader checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
