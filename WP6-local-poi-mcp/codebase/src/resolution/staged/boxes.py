"""Sorting candidates into boxes (Part A 9.4).

Each candidate goes into exactly one box, tried in this order: PASSES (a
bundle passes an accept rule and there is no unresolved major conflict),
RULED_OUT (every current bundle is ruled out), RIVAL (only when another
candidate passes: same name, same spot, no unit or building clash) and
STILL_POSSIBLE (anything else). The boxes never merge anything on their own.
"""

from src.resolution.staged.safeguards import SAME_NAME

BOX_ORDER = ("PASSES", "RULED_OUT", "RIVAL", "STILL_POSSIBLE")


def is_rival_bundle(ev):
    """Same name, same spot (CLOSE or SAME_BUILDING), no unit or building clash.
    Reading of Part A: a candidate is a rival if any one current bundle qualifies."""
    return (ev["name"] in SAME_NAME
            and (ev["spatial"] == "CLOSE" or ev["building"] == "SAME_BUILDING")
            and ev["unit"] != "UNIT_CONFLICT"
            and ev["building"] != "DIFFERENT_BUILDING")


class PossibleDuplicateExcuse:
    """Part A 9.4 draft, switched off: a place created by R8 as the possible
    duplicate of candidate X is not a rival when X is the one that passes."""

    def __init__(self, enabled):
        self.enabled = enabled

    def excused(self, info, passing):
        return self.enabled and len(passing) == 1 and info["possible_duplicate_of"] == passing[0]

    def match_past_it(self, rule, boxes, infos):
        """For reporting: an R5 match made while a possible duplicate of the
        winner was among the candidates (Part A 9.4: its own report group)."""
        if not self.enabled or rule != "R5":
            return False
        winner = boxes["PASSES"][0]
        return any(i["possible_duplicate_of"] == winner for p, i in infos.items() if p != winner)


class BoxSorter:
    def __init__(self, policy):
        self.possible_duplicate = PossibleDuplicateExcuse(policy.possible_duplicate_rule)

    def sort(self, infos):
        """Sets each info["box"] (and info["accept_rule"]); returns box -> place IDs."""
        passing = [p for p, i in infos.items() if any(b["p0_ok"] for b in i["bundles"])]
        for p, i in infos.items():
            if p in passing:
                i["box"] = "PASSES"
                i["accept_rule"] = next(b["accept_rule_name"] for b in i["bundles"] if b["p0_ok"])
            elif all(b["ruled_out_by"] for b in i["bundles"]):
                i["box"] = "RULED_OUT"
            elif passing and any(is_rival_bundle(b["evidence"]) for b in i["bundles"]) \
                    and not self.possible_duplicate.excused(i, passing):
                i["box"] = "RIVAL"
            else:
                i["box"] = "STILL_POSSIBLE"
            i.setdefault("accept_rule", None)
        return {k: [p for p, i in infos.items() if i["box"] == k] for k in BOX_ORDER}
