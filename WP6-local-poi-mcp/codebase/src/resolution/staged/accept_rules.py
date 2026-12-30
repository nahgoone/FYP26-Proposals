"""The accept rules (Part A 9.1 and 9.3). A candidate can only be MATCHed if
one of its bundles passes an accept rule that is switched on.

P0  full location agreement: same name (exact or token), address agrees with
    the safeguards passing, CLOSE, no reliable category clash, and no
    unresolved major conflict in any current bundle of the candidate.
P1  the same with a trusted alias as the name (KNOWN_ALIAS).
P2  (off) same name and only one kind of location evidence.
P3  (off) Part B's test setting T2: same name + the same validated phone.
"""

from src.resolution.staged.safeguards import ADDRESS_AGREES, MISSING_UNIT, SAME_NAME


class StrictLocationRule:
    """P0, or P1 when the name state is KNOWN_ALIAS. A name that differs only by
    a branch label (BRANCH_EQUIVALENT, candidate rule B) never passes: the label
    can name a branch or a part of a place."""
    NAMES = SAME_NAME - {"BRANCH_EQUIVALENT"}

    def check(self, ev, safeguards_failed):
        """Returns (passes before major conflicts, failed parts)."""
        failed = []
        if ev["name"] not in self.NAMES:
            failed.append("name")
        if ev["address"] not in ADDRESS_AGREES:
            failed.append("address")
        if ev["spatial"] != "CLOSE":
            failed.append("distance")
        # Category: no reliable clash exists in v1 (INCOMPATIBLE never appears).
        if safeguards_failed:
            failed.append("safeguards")
        return not failed, failed

    @staticmethod
    def label(ev):
        return "P1" if ev["name"] == "KNOWN_ALIAS" else "P0"


class OneLocationRule:
    """P2 (Part A 9.3, switched off): same name (exact or token), no major
    conflict, the safeguards pass, and either the address agrees while one side
    has no map point, or the points are CLOSE while one side has no address.
    Candidate rule C never reaches this rule: a needed unit must still match."""
    label = "P2"

    def __init__(self, enabled):
        self.enabled = enabled

    def passes(self, ev, conflicts, safeguards_failed, unit_required):
        if not self.enabled or conflicts or safeguards_failed:
            return False
        if unit_required and ev["unit"] in MISSING_UNIT:
            return False
        if ev["name"] not in ("EXACT_NORMALIZED", "TOKEN_EQUIVALENT"):
            return False
        return ((ev["address"] in ADDRESS_AGREES and ev["spatial"] == "MISSING")
                or (ev["spatial"] == "CLOSE" and ev["address"] == "MISSING"))


class NameAndPhoneRule:
    """P3 as Part B's test setting T2 (switched off): exact or token name, the
    same validated phone, a compatible category, no conflict, and only one
    candidate (the caller checks that)."""
    label = "T2"

    def __init__(self, enabled):
        self.enabled = enabled

    def passes(self, ev, conflicts, only_candidate):
        return (self.enabled and only_candidate
                and ev["name"] in ("EXACT_NORMALIZED", "TOKEN_EQUIVALENT") and ev["phone"] == "EXACT"
                and ev["category"] in ("EXACT_CATEGORY", "COMPATIBLE") and not conflicts)


class AcceptRules:
    def __init__(self, policy):
        self.strict = StrictLocationRule()
        self.p2 = OneLocationRule(policy.p2_one_location)
        self.p3 = NameAndPhoneRule(policy.t2_phone_rule)

    def evaluate(self, ev, conflicts, safeguards_failed, unit_required, only_candidate):
        """Returns (passes, label of the rule that passed or of the strict rule, failed parts)."""
        ok, failed = self.strict.check(ev, safeguards_failed)
        label = self.strict.label(ev)
        if ok and not conflicts:
            return True, label, failed
        if self.p2.passes(ev, conflicts, safeguards_failed, unit_required):
            return True, self.p2.label, failed
        if self.p3.passes(ev, conflicts, only_candidate):
            return True, self.p3.label, failed
        return False, label, failed
