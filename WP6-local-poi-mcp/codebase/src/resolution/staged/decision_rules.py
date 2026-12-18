"""The ordered decision rules (Part A 9.5). Top to bottom, the first rule that
applies decides. R0, R1 and R2 act earlier (known_listing.py); R3 and R4 act
after the searches; R5 to R9 act after the boxes.
"""

OUTCOME = {"R1": "MATCH", "R2": "MATCH", "R3": "AMBIGUOUS", "R4": "NEW", "R5": "MATCH",
           "R6": "AMBIGUOUS", "R7": "AMBIGUOUS", "R8": "AMBIGUOUS", "R9": "NEW"}
REASON = {
    "R1": "MATCH_EXACT_NATIVE_ID", "R2": "MATCH_EXISTING_SOURCE_KEY",
    "R3": "AMBIGUOUS_CANDIDATE_OVERFLOW", "R4": "NEW_NO_CANDIDATE",
    "R5": "MATCH_MULTI_FIELD_CORROBORATION", "R6": "AMBIGUOUS_MULTIPLE_PLAUSIBLE",
    "R7": "AMBIGUOUS_CONFLICTING_EVIDENCE", "R8": "AMBIGUOUS_INSUFFICIENT_EVIDENCE",
    "R9": "NEW_ALL_CANDIDATES_RULED_OUT",
}


class DecisionRule:
    rule_id = ""

    def applies(self, state):
        raise NotImplementedError


# ---- after the searches ------------------------------------------------------

class SearchCutOff(DecisionRule):
    """R3: a search hit its limit and is not complete enough (Part A 8.4)."""
    rule_id = "R3"

    def applies(self, state):
        s = state["search"]
        return s["any_cut_off"] and not s["all_complete_enough"]


class NothingFound(DecisionRule):
    """R4: all searches finished and found no candidates."""
    rule_id = "R4"

    def applies(self, state):
        return not state["candidates"]


# ---- after the boxes ---------------------------------------------------------

class OneSafeWinner(DecisionRule):
    """R5: exactly one candidate passes, and no rival."""
    rule_id = "R5"

    def applies(self, state):
        b = state["boxes"]
        return len(b["PASSES"]) == 1 and not b["RIVAL"]


class SeveralInTheRunning(DecisionRule):
    """R6: two or more pass; or one passes and a rival exists; or none passes
    and two or more are still possible. Never pick the first or the best looking."""
    rule_id = "R6"

    def applies(self, state):
        b = state["boxes"]
        return (len(b["PASSES"]) >= 2 or (b["PASSES"] and b["RIVAL"])
                or (not b["PASSES"] and len(b["STILL_POSSIBLE"]) >= 2))


class OneLeftButClashes(DecisionRule):
    """R7: none passes; exactly one is still possible and it has a major conflict."""
    rule_id = "R7"

    def applies(self, state):
        b = state["boxes"]
        return (not b["PASSES"] and len(b["STILL_POSSIBLE"]) == 1
                and bool(state["infos"][b["STILL_POSSIBLE"][0]]["conflicts"]))


class OneLeftNotEnoughProof(DecisionRule):
    """R8: none passes; exactly one is still possible, with no major conflict."""
    rule_id = "R8"

    def applies(self, state):
        b = state["boxes"]
        return not b["PASSES"] and len(b["STILL_POSSIBLE"]) == 1


class AllRuledOut(DecisionRule):
    """R9: candidates exist, none passes, and every one is ruled out."""
    rule_id = "R9"

    def applies(self, state):
        return True


AFTER_SEARCHES = (SearchCutOff, NothingFound)
AFTER_BOXES = (OneSafeWinner, SeveralInTheRunning, OneLeftButClashes, OneLeftNotEnoughProof, AllRuledOut)


class DecisionRules:
    def __init__(self, after_searches=AFTER_SEARCHES, after_boxes=AFTER_BOXES):
        self.after_searches = [r() for r in after_searches]
        self.after_boxes = [r() for r in after_boxes]

    def first(self, rules, state):
        for rule in rules:
            if rule.applies(state):
                return rule.rule_id
        return None
