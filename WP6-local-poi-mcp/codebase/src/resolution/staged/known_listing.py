"""Step 2 of Part A: have we seen this exact listing? (Part A 8.1; rules R0, R1, R2)

R0  two places claim one listing: a data error that stops the batch.
R1  exactly one place owns this (provider, listing ID): reuse it.
R2  the record has no listing ID, and its backup key has exactly one owner:
    reuse that listing's place. A backup key is not proof of a real place
    (Part A 8.1); it only recognises a record that came back.
"""

from src.resolution.staged.lookups import source_key_of


class FallbackKey:
    """R2's backup key, built only for a record with no listing ID:
    provider + cleaned exact name + house number and street + postcode.
    If any piece is missing there is no key. Proposal, to agree with storage."""

    def __init__(self, enabled):
        self.enabled = enabled

    def key_for(self, record):
        if not self.enabled or record["provider_record_id"] is not None:
            return None
        a = record["address"]
        pieces = (record["provider_id"], record["name"]["exact_key"],
                  a["house_number"] if a["status"]["house_number"] == "PRESENT" else None,
                  a["street"] if a["status"]["street"] == "PRESENT" else None,
                  a["postcode"] if a["status"]["postcode"] == "PRESENT" else None)
        if any(not p for p in pieces):
            return None
        return "|".join(pieces)


class KnownListingCheck:
    def __init__(self, policy):
        self.fallback = FallbackKey(policy.r2_fallback_key)

    def check(self, record, view):
        """Returns {"rule": "R0" | "R1" | "R2", ...} or None (go on to the searches)."""
        if record["provider_record_id"] is not None:
            key = source_key_of(record)
            owners = view.source_owners(key)
            if len(owners) > 1:
                return {"rule": "R0", "error": "DUPLICATE_NATIVE_ID_ASSIGNMENT", "owners": sorted(owners)}
            if len(owners) == 1:
                return {"rule": "R1", "poi_id": next(iter(owners)), "key": key}
            return None
        fkey = self.fallback.key_for(record)
        if fkey is None:
            return None
        found = view.fallback_key_sources(fkey)
        owners = {poi for _, poi in found}
        if len(owners) == 1:
            key = sorted(k for k, _ in found)[0]
            return {"rule": "R2", "poi_id": next(iter(owners)), "key": key, "fallback_key": fkey}
        return None
