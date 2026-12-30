"""Safeguards for buildings, units and names (Part A 9.2), and major conflicts (9.1).

The safeguards apply inside the accept rules P0 and P1 (not to R1 or R2,
which only reuse a known listing). Where each one lives:
  G1 Enough building evidence     implied by address agreement (both house
                                  number and street present and equal)
  G2 When a unit is needed        UnitNeeded below
  G3 Unit must match when needed  UnitMustMatch below
  G4 Known disagreement           KnownDisagreement below (unit clash, postcode clash)
  G5 Other sources of the place   each bundle is checked on its own, so a source
                                  with no unit never blocks a bundle whose unit matches
  G6 Venues across units          no automatic exception exists, so nothing to code
  G7 Building designators         Designators below, and DIFFERENT_BUILDING in evidence.py
  G8 One name inside another      the NAME_CONTAINMENT flag in evidence.py (name stays DIFFERENT)
"""

SAME_NAME = {"EXACT_NORMALIZED", "TOKEN_EQUIVALENT", "KNOWN_ALIAS",
             "CORE_EQUIVALENT", "BRANCH_EQUIVALENT"}   # last two: candidate rule B only
ADDRESS_AGREES = {"EXACT_NORMALIZED", "COMPONENT_AGREEMENT"}
MISSING_UNIT = {"MISSING_INCOMING", "MISSING_STORED", "MISSING_BOTH"}


def major_conflicts(ev):
    """Part A 9.1: a unit clash in the same building, different postcodes,
    different buildings (including designators), FAR apart. A verified
    different branch and a reliable category clash cannot occur in v1 (no
    source supplies them)."""
    out = []
    if ev["unit"] == "UNIT_CONFLICT":
        out.append("UNIT_CONFLICT")
    if ev["postcode"] == "POSTCODE_DIFFERENT":
        out.append("POSTCODE_DIFFERENT")
    if ev["building"] == "DIFFERENT_BUILDING":
        out.append("DIFFERENT_BUILDING")
    if ev["spatial"] == "FAR":
        out.append("FAR")
    return out


def has_unit_sign(addr):
    return addr["unit_mentioned"] or addr["status"]["unit"] in ("PRESENT", "UNPARSED")


def building_context(compared):
    """For G2, from the candidates found (which include every stored place at
    the same house number + street): the distinct units held in the same
    building, and the places with the incoming record's name in that building.
    Reading of Part A: G2's "store holds" check uses the places the searches found."""
    units, same_name_places = set(), set()
    for poi_id, entries in compared.items():
        for c in entries:
            if c["evidence"]["building"] != "SAME_BUILDING":
                continue
            if c["_stored_unit"]:
                units.add(c["_stored_unit"])
            if c["evidence"]["name"] in SAME_NAME:
                same_name_places.add(poi_id)
    return {"units": units, "same_name_places": same_name_places}


class UnitNeeded:
    """G2: a unit must match if either record has a unit or a sign of one, or
    the store holds, in the same building, places with different units or two
    places with the incoming record's name. Possible-duplicate draft (off by
    default): against candidate X, a place that is X's possible duplicate does
    not count towards "two places with the same name"."""

    def __init__(self, policy):
        self.policy = policy

    def required(self, incoming, c, ctx, poi_id, view):
        if has_unit_sign(incoming["address"]) or c["_stored_has_unit_sign"]:
            return True, "unit present on a record"
        if len(ctx["units"]) >= 2:
            return True, "several units in this building"
        same = set(ctx["same_name_places"])
        if self.policy.possible_duplicate_rule:
            same = {p for p in same if (view.place(p) or {}).get("possible_duplicate_of") != poi_id}
        if len(same) >= 2:
            return True, "two places with this name in this building"
        return False, None


class Safeguard:
    """One check inside the accept rules. Each gets the policy; most need no setting."""
    code = ""

    def __init__(self, policy):
        self.policy = policy

    def failed(self, ev, unit_required):
        raise NotImplementedError


class Designators(Safeguard):
    """G7: a designator on one side only leaves the building unresolved, so
    no automatic match. Checked only when the address agrees."""
    code = "G7"

    def failed(self, ev, unit_required):
        return ev["address"] in ADDRESS_AGREES and ev["building"] == "UNKNOWN"


class KnownDisagreement(Safeguard):
    """G4: a unit clash or a postcode clash blocks P0/P1."""
    code = "G4"

    def failed(self, ev, unit_required):
        return ev["unit"] == "UNIT_CONFLICT" or ev["postcode"] == "POSTCODE_DIFFERENT"


class UnitMustMatch(Safeguard):
    """G3: if a unit is required, the bundle must have UNIT_EXACT. A missing
    or unparsed unit is UNIT_UNRESOLVED, not a clash. Candidate rule C (off):
    a missing unit does not fail; an unparsed one still does."""
    code = "G3"

    def failed(self, ev, unit_required):
        if self.policy.missing_unit_accepted and ev["unit"] in MISSING_UNIT:
            return False
        return unit_required and ev["unit"] not in ("UNIT_EXACT", "UNIT_CONFLICT")


ALL_SAFEGUARDS = (Designators, KnownDisagreement, UnitMustMatch)


class Safeguards:
    def __init__(self, policy, checks=ALL_SAFEGUARDS):
        self.unit_needed = UnitNeeded(policy)
        self.checks = [c(policy) for c in checks]

    def evaluate(self, incoming, c, ctx, poi_id, view):
        """Returns (failed safeguard codes, sorted; unit_required)."""
        required, _ = self.unit_needed.required(incoming, c, ctx, poi_id, view)
        failed = {s.code for s in self.checks if s.failed(c["evidence"], required)}
        return sorted(failed), required
