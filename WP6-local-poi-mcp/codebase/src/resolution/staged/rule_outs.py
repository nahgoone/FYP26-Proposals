"""The rule-out rules (Part A 9.4). A candidate is ruled out when each of its
current bundles is ruled out by at least one rule. A wrong rule-out gives a
split (the cheap error), never an over-merge. Rules are tried in this order;
the first that applies names the bundle's rule-out.
"""

from src.resolution.staged.safeguards import ADDRESS_AGREES


class VerifiedDifferent:
    """X3: an independently verified relation says it is a different branch or venue."""

    def applies(self, ev, verified_different):
        return "X3" if verified_different else None


class FarApart:
    """X1: both sides have valid current points, beyond the conflict radius."""

    def applies(self, ev, verified_different):
        return "X1" if ev["spatial"] == "FAR" else None


class DifferentNameAndSpot:
    """X2: the name is DIFFERENT and there is a location difference (a
    different building, a unit clash, or beyond the accept radius with no
    address agreement). With the X2 relaxation (on by default, adopted by the
    supervisor), a DIFFERENT name at an agreeing address is also ruled out,
    labelled X2_SAME_ADDRESS."""

    def __init__(self, relaxed):
        self.relaxed = relaxed

    def applies(self, ev, verified_different):
        if ev["name"] != "DIFFERENT":
            return None
        location_difference = (
            ev["building"] == "DIFFERENT_BUILDING"
            or ev["unit"] == "UNIT_CONFLICT"
            or (ev["spatial"] in ("INTERMEDIATE", "FAR") and ev["address"] not in ADDRESS_AGREES))
        if location_difference:
            return "X2"
        if self.relaxed and ev["address"] in ADDRESS_AGREES:
            return "X2_SAME_ADDRESS"
        return None


class RuleOuts:
    def __init__(self, policy):
        self.rules = [VerifiedDifferent(), FarApart(), DifferentNameAndSpot(policy.x2_same_address)]

    def first(self, ev, verified_different=False):
        for rule in self.rules:
            code = rule.applies(ev, verified_different)
            if code:
                return code
        return None
