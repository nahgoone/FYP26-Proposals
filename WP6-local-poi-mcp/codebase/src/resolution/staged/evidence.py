"""Evidence: comparing a candidate with the incoming record, field by field.

Follows Match Guide Part A 8.5 (one whole bundle at a time) and 8.6 (the
evidence states). For every field the state is found in this order:
NOT_EVALUATED -> MISSING -> the field's own states -> UNKNOWN (only when a
value exists but cannot be read). A difference counts only between values
that are present and readable on both sides (Part A 6.3: missing is not
disagreement). No confidence number is made (Part A 8.6, "feature scores").

Readings of Part A used here: name containment gets both labels; the same
business domain ignores a leading "www."; an unreadable house number gives
UNKNOWN unless another readable part clearly differs.
"""

from collections import Counter
from dataclasses import replace

from src.resolution.staged.categories import compare_categories
from src.resolution.staged.cleaning import haversine_m
from src.resolution.staged.safeguards import has_unit_sign
from src.resolution.staged.policy import (ACCEPT_RADIUS_M, CONFLICT_RADIUS_M, T4_ACCEPT_RADIUS_M,
                                          T4_CONFLICT_RADIUS_M, T4_LARGE_PLACE_LABELS)

ADDRESS_PARTS = ("house_number", "street", "designator", "locality")


# --------------------------------------------------------------------------
# Name (Part A 8.6; safeguard G8 in 9.2)
# --------------------------------------------------------------------------

def hotel_against_restaurant(inc, sto):
    """The exception of candidate rule B (Part A 9.3): one name has the word
    "restaurant" and the other does not, and at least one has "hotel"."""
    a, b = set((inc["token_key"] or "").split()), set((sto["token_key"] or "").split())
    return ("restaurant" in a) != ("restaurant" in b) and "hotel" in a | b


def compare_name(inc, sto, settings=None):
    """Returns (state, flags, strict_block). strict_block is None unless the
    NAME_CONTAINMENT flag is set (both readings are recorded).
    CORE_EQUIVALENT / BRANCH_EQUIVALENT (candidate rule B) only when their test
    switch is on; BundleComparer applies the hotel and restaurant exception."""
    if inc["raw"] is None or sto["raw"] is None:
        return "MISSING", [], None
    if not inc["token_key"] or not sto["token_key"]:
        return "UNKNOWN", [], None            # an empty key never equals anything
    if inc["exact_key"] == sto["exact_key"]:
        return "EXACT_NORMALIZED", [], None
    if inc["token_key"] == sto["token_key"]:
        return "TOKEN_EQUIVALENT", [], None
    # KNOWN_ALIAS: no trusted aliases exist in v1 (Part A 9.3).
    fillers = bool(settings and settings.name_filler_words)
    if fillers and inc.get("core_key") and inc["core_key"] == sto.get("core_key"):
        return "CORE_EQUIVALENT", [], None
    if settings and settings.name_branch_tag:
        plain = "core_key" if fillers else "token_key"
        tagged = "branch_core_key" if fillers else "branch_token_key"
        # Exactly one side has a branch tag: its text before the tag must equal
        # the other side's whole name. Two different tags stay DIFFERENT.
        for x, y in ((inc, sto), (sto, inc)):
            if x.get(tagged) and not y.get(tagged) and y.get(plain) and x[tagged] == y[plain]:
                return "BRANCH_EQUIVALENT", [], None
    a, b = inc["token_key"].split(), sto["token_key"].split()
    longer, shorter = (a, b) if len(a) > len(b) else (b, a)
    if len(longer) > len(shorter) and not (Counter(shorter) - Counter(longer)):
        n = len(shorter)
        block = any(longer[i:i + n] == shorter for i in range(len(longer) - n + 1))
        return "DIFFERENT", ["NAME_CONTAINMENT"], block      # G8
    return "DIFFERENT", [], None


# --------------------------------------------------------------------------
# Address and building (Part A 8.6 rows "Address" and "Building"; G7)
# --------------------------------------------------------------------------

def _part_view(inc, sto, part):
    """One address part on both sides: ('both', equal?) when present and
    readable on both; 'unreadable' when either is UNPARSED; 'one' when only
    one side has it; 'none' when neither has it."""
    si, ss = inc["status"][part], sto["status"][part]
    if "UNPARSED" in (si, ss):
        return ("unreadable", None)
    if si == "PRESENT" and ss == "PRESENT":
        return ("both", inc[part] == sto[part])
    if si == "PRESENT" or ss == "PRESENT":
        return ("one", None)
    return ("none", None)


def _missing_house_or_street(addr):
    return addr["status"]["house_number"] == "MISSING" or addr["status"]["street"] == "MISSING"


def compare_address(inc, sto):
    if _missing_house_or_street(inc) or _missing_house_or_street(sto):
        return "MISSING"
    views = {p: _part_view(inc, sto, p) for p in ADDRESS_PARTS}
    if any(v == ("both", False) for v in views.values()):
        return "ADDRESS_DIFFERENT"            # a clear difference wins
    if any(v[0] == "unreadable" for v in views.values()):
        return "UNKNOWN"                      # e.g. house number "10-12" (TC25)
    # House number and street are present and equal here.
    if all(views[p][0] in ("both", "none") for p in ("designator", "locality")):
        return "EXACT_NORMALIZED"             # a part missing on both sides counts as equal
    return "COMPONENT_AGREEMENT"              # designator/locality missing on one side


def compare_building(inc, sto):
    if _missing_house_or_street(inc) or _missing_house_or_street(sto):
        return "MISSING"
    views = {p: _part_view(inc, sto, p) for p in ADDRESS_PARTS}
    if any(v == ("both", False) for v in views.values()):
        return "DIFFERENT_BUILDING"           # includes Tower A vs Tower B (G7)
    if any(v[0] == "unreadable" for v in views.values()):
        return "UNKNOWN"
    if views["designator"][0] == "one":
        return "UNKNOWN"                      # designator on one side only (G7)
    return "SAME_BUILDING"                    # localities equal or missing; designators equal or both absent


def compare_unit(inc, sto, building):
    if building not in ("SAME_BUILDING", "UNKNOWN"):
        return "NOT_EVALUATED"
    si, ss = inc["status"]["unit"], sto["status"]["unit"]
    if si == "MISSING" and ss == "MISSING":
        return "MISSING_BOTH"
    if si == "MISSING":
        return "MISSING_INCOMING"
    if ss == "MISSING":
        return "MISSING_STORED"
    if building == "SAME_BUILDING" and si == "PRESENT" and ss == "PRESENT":
        return "UNIT_EXACT" if inc["unit"] == sto["unit"] else "UNIT_CONFLICT"
    return "UNKNOWN"                          # unparsed unit, or building unknown


# --------------------------------------------------------------------------
# Postcode, distance, phone, website (Part A 8.6)
# --------------------------------------------------------------------------

def compare_postcode(inc_rec, sto_rec):
    si = inc_rec["address"]["status"]["postcode"]
    ss = sto_rec["address"]["status"]["postcode"]
    if si == "MISSING" or ss == "MISSING":
        return "MISSING"
    if si != "PRESENT" or ss != "PRESENT" or inc_rec["country"] != sto_rec["country"]:
        return "UNKNOWN"                      # a postcode that cannot be read
    return "POSTCODE_EXACT" if inc_rec["address"]["postcode"] == sto_rec["address"]["postcode"] \
        else "POSTCODE_DIFFERENT"


def _large_place(entries):
    return any(e["label"] in T4_LARGE_PLACE_LABELS for e in entries)


def compare_distance(inc_rec, sto_rec, settings):
    """Returns (state, metres, radii). T4 (off by default) widens CLOSE and
    FAR only when BOTH records carry a large-place label (Part B, B.2)."""
    accept, conflict, used = ACCEPT_RADIUS_M, CONFLICT_RADIUS_M, "T3"
    if settings.t4_large_places and _large_place(inc_rec["categories"]) and _large_place(sto_rec["categories"]):
        accept, conflict, used = T4_ACCEPT_RADIUS_M, T4_CONFLICT_RADIUS_M, "T4"
    if inc_rec["point"] is None or sto_rec["point"] is None:
        return "MISSING", None, used
    d = haversine_m(inc_rec["point"], sto_rec["point"])
    if d <= accept:
        state = "CLOSE"
    elif d > conflict:
        state = "FAR"
    else:
        state = "INTERMEDIATE"
    return state, round(d, 2), used


def compare_phone(inc, sto):
    if inc["status"] == "MISSING" or sto["status"] == "MISSING":
        return "MISSING"
    if inc["status"] != "PRESENT" or sto["status"] != "PRESENT":
        return "UNKNOWN"                      # cannot be validated
    return "EXACT" if inc["key"] == sto["key"] else "DIFFERENT"


def _domain(host):
    return host[4:] if host and host.startswith("www.") else host   # a reading of Part A


def compare_website(inc, sto):
    if inc["status"] == "MISSING" or sto["status"] == "MISSING":
        return "MISSING"
    if "provider_reference" in (inc["kind"], sto["kind"]):
        return "PROVIDER_REFERENCE_ONLY"      # a listing link never proves identity
    if inc["status"] != "PRESENT" or sto["status"] != "PRESENT":
        return "UNKNOWN"
    if inc["key"] == sto["key"]:
        return "EXACT_URL"
    if _domain(inc["host"]) == _domain(sto["host"]):
        return "SAME_BUSINESS_DOMAIN"         # weak support only (Part A 7.2, 7.5)
    return "DIFFERENT"


# --------------------------------------------------------------------------
# One bundle, one candidate (Part A 8.5)
# --------------------------------------------------------------------------

def compare_bundle(incoming, bundle, settings):
    name, flags, strict_block = compare_name(incoming["name"], bundle["name"], settings)
    building = compare_building(incoming["address"], bundle["address"])
    spatial, metres, radii = compare_distance(incoming, bundle, settings)
    category = compare_categories(incoming["categories"], bundle["categories"])
    evidence = {
        "name": name,
        "address": compare_address(incoming["address"], bundle["address"]),
        "building": building,
        "unit": compare_unit(incoming["address"], bundle["address"], building),
        "postcode": compare_postcode(incoming, bundle),
        "spatial": spatial,
        "distance_m": metres,
        "category": category["state"],
        "phone": compare_phone(incoming["phone"], bundle["phone"]),
        "website": compare_website(incoming["url"], bundle["url"]),
    }
    same_provider_other_id = (bundle["provider_id"] == incoming["provider_id"]
                              and (incoming["provider_record_id"] is None
                                   or bundle["provider_record_id"] != incoming["provider_record_id"]))
    return {
        "bundle_ref": bundle["bundle_ref"],
        "bundle_provider_id": bundle["provider_id"],
        "evidence": evidence,
        "flags": flags,
        "name_containment_strict_block": strict_block,
        "category_pair": category["pair"],
        "radii": radii,
        "not_evaluated": [k for k, v in evidence.items() if v == "NOT_EVALUATED"],
        "same_provider_other_id": same_provider_other_id,
        # For counting only: could T4 apply to this pair at all?
        "both_large_place": _large_place(incoming["categories"]) and _large_place(bundle["categories"]),
    }


class BundleComparer:
    """Compares the incoming record with candidate places, one whole bundle
    (one current source record) at a time, never blended (Part A 8.5)."""

    def __init__(self, policy):
        self.policy = policy
        self.without_b_names = replace(policy, name_filler_words=False, name_branch_tag=False)

    def compare(self, incoming, bundle):
        return compare_bundle(incoming, bundle, self.policy)

    def compare_candidate(self, incoming, view, poi_id):
        """One entry per current bundle of the candidate place. If the hotel and
        restaurant exception holds for one bundle, the whole place loses the two
        name states of candidate rule B."""
        bundles = view.place_bundles(poi_id)
        policy = self.policy
        if (policy.name_filler_words or policy.name_branch_tag) and any(
                hotel_against_restaurant(incoming["name"], b["name"]) for b in bundles):
            policy = self.without_b_names
        return [{**compare_bundle(incoming, b, policy), **self.stored_facts(b)} for b in bundles]

    @staticmethod
    def stored_facts(bundle):
        """What the unit safeguards need to know about the stored listing itself."""
        a = bundle["address"]
        return {"source_key": bundle["source_key"],
                "_stored_unit": a["unit"] if a["status"]["unit"] == "PRESENT" else None,
                "_stored_has_unit_sign": has_unit_sign(a)}
