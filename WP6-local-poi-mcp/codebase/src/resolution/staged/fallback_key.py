"""Rule R2: recognise a returning record that has no listing ID (Part A 8.1).

The fallback key has five parts: provider | exact name | map point | unit |
category. It is made for every record with a name and a map point, also when
the record has a listing ID, and saved in the match index. It is used only when
an incoming record has no listing ID, and it is never shown or saved as one.

The same key is not enough. FallbackKeyRule asks three questions, one method
each: is there one owner, is there no conflict, is there no unit problem? If one
answer is no, R2 does not apply and the normal searches decide.

R2 cannot act yet: the shared batch format still requires a listing ID.
"""

from src.resolution.staged.evidence import BundleComparer
from src.resolution.staged.safeguards import UnitNeeded, building_context, major_conflicts
from src.resolution.staged.searches import AddressSearch


def fallback_key_of(record):
    """The five parts of a clean record or a bundle, or None without a name or a
    map point. The name is part of the key, so the key is cleared with it."""
    name, point = record["name"]["exact_key"], record["point"]
    if not name or point is None:
        return None
    return " | ".join((record["provider_id"], name, f"{point[0]:.5f},{point[1]:.5f}",
                       _unit(record["address"]), _categories(record["raw"].get("categories"))))


def _unit(address):
    return {"PRESENT": address["unit"], "MISSING": "-"}.get(address["status"]["unit"], "unreadable")


def _categories(words):
    """The provider's own words, not our labels."""
    return ",".join(sorted({" ".join(str(w).lower().split()) for w in words or []} - {""})) or "-"


class FallbackKeyRule:
    def __init__(self, policy):
        self.enabled = policy.r2_fallback_key
        self.comparer = BundleComparer(policy)
        self.unit_needed = UnitNeeded(policy)
        self.address_search = AddressSearch()

    def key_for(self, record):
        """The key to save with a listing; None when the rule is switched off."""
        return fallback_key_of(record) if self.enabled else None

    def check(self, record, view):
        key = self.key_for(record)
        if key is None:
            return None
        found = self.one_owner(key, view)
        if found is None:
            return None
        poi_id, listing = found
        if not self.no_conflict(record, poi_id, view) or not self.no_unit_problem(record, poi_id, listing, view):
            return None
        return {"rule": "R2", "poi_id": poi_id, "key": listing, "fallback_key": key}

    def one_owner(self, key, view):
        """Exactly one place has the key on a current bundle: (place, listing).
        With several such listings, the first in the order of their IDs."""
        found = view.fallback_key_sources(key)
        if len({poi_id for _, poi_id in found}) != 1:
            return None
        return found[0][1], min((listing for listing, _ in found), key=lambda k: (k[1], k[0]))

    def no_conflict(self, record, poi_id, view):
        """No current bundle of the place shows a major conflict."""
        return not any(major_conflicts(c["evidence"]) for c in self.comparer.compare_candidate(record, view, poi_id))

    def no_unit_problem(self, record, poi_id, listing, view):
        """If a unit is needed (G2), it must be equal. The address search comes
        first, because G2 needs the other places in the building. Candidate
        rule C (a missing unit is accepted) never works here."""
        outcome = self.address_search.run(record, view, None)
        places, cut_off = (outcome[0], outcome[1]) if outcome else ([], False)
        if cut_off:
            return False
        context = building_context({p: self.comparer.compare_candidate(record, view, p) for p in places})
        same = next(c for c in self.comparer.compare_candidate(record, view, poi_id) if c["source_key"] == listing)
        needed, _ = self.unit_needed.required(record, same, context, poi_id, view)
        return not needed or same["evidence"]["unit"] == "UNIT_EXACT"
