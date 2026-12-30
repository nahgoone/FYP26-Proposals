"""Step 2 of Part A: have we seen this exact listing? (Part A 8.1; rules R0, R1, R2)

R0  two places claim one listing: a data error that stops the batch.
R1  exactly one place owns this (provider, listing ID): reuse it.
R2  the record has no listing ID, but its fallback key (fallback_key.py) belongs to
    one place and nothing speaks against it: reuse that listing.
"""

from src.resolution.staged.fallback_key import FallbackKeyRule
from src.resolution.staged.lookups import source_key_of


class KnownListingCheck:
    def __init__(self, policy):
        self.fallback = FallbackKeyRule(policy)

    def check(self, record, view):
        """Returns {"rule": "R0" | "R1" | "R2", ...} or None (go on to the searches)."""
        if record["provider_record_id"] is None:
            return self.fallback.check(record, view)
        key = source_key_of(record)
        owners = view.source_owners(key)
        if len(owners) > 1:
            return {"rule": "R0", "error": "DUPLICATE_NATIVE_ID_ASSIGNMENT", "owners": sorted(owners)}
        if len(owners) == 1:
            return {"rule": "R1", "poi_id": next(iter(owners)), "key": key}
        return None
