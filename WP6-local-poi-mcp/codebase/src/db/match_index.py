"""Student A proposal (commit 2): SQL for the match index and the matching lookups.

The staged resolver (src/resolution/staged/) asks storage the read-only
questions listed in src.models.resolution.MatchingView. This module answers
them from the poi_match_index table on a caller-owned connection, and writes
the index rows that ingestion takes from the plan. It never commits.

Each poi_match_index row belongs to one stored observation and holds the
cleaned keys and the cleaned copy ("bundle") of its listing's current details
at that time. "Current" means the newest observed_at, not the batch loaded
last: the resolver works that out before the row is written (lookups.py,
ReturningListing). So the listing's *current* row here is the one with the
highest version, the newest row on a tie. Results come back in the order each
listing was first stored, which is the order the in-memory index uses, so the
matching makes the same decisions with either.

The end-of-project clear empties the keys and the bundle ('{}') of Google and
Yelp rows and keeps the row, its IDs and its version. Such a listing is left
out of every search. When it comes back, its ID is still recognised and its
new details become the next version.

Searches first pick the listings with the indexed key columns, then read only
those listings' current rows, and check each bundle with the same test the
in-memory index uses (src.resolution.staged.lookups), because an older
version may share a key that the current one no longer has.

Trusted other names and verified-different pairs (Match Guide Part A 9.1 and
9.4) have no table yet: no provider sends them. Those lookups return nothing.

See docs/student-a-proposals.md, change 5.
"""

import json
import math
import sqlite3

from src.db.repository import json_text
from src.resolution.staged.cleaning import haversine_m
from src.resolution.staged.lookups import (emptied_bundle, same_house_and_street, same_name,
                                           same_phone, same_postcode, same_website)

EARTH_RADIUS_M = 6_371_008.8

EMPTIED = "{}"      # the bundle of a listing that the end-of-project clear emptied

# One listing's current row, and the row it was first stored in. Both use the
# index idx_match_source, so the cost does not grow with the other listings.
_CURRENT_ROW = """(SELECT rowid FROM poi_match_index
    WHERE provider_id = {listing}.provider_id AND provider_record_id = {listing}.provider_record_id
    ORDER BY version DESC, rowid DESC LIMIT 1)"""
_FIRST_ROW = """(SELECT MIN(rowid) FROM poi_match_index
    WHERE provider_id = picked.provider_id AND provider_record_id = picked.provider_record_id)"""

# The picked listings, in first-stored order, each with its current row's bundle and place.
_CURRENT = f"""
WITH picked AS (SELECT DISTINCT provider_id, provider_record_id FROM ({{sources}}))
SELECT s.poi_id, m.bundle_json, picked.provider_id, picked.provider_record_id
FROM picked
JOIN poi_sources s ON s.provider_id = picked.provider_id
                  AND s.provider_record_id = picked.provider_record_id
JOIN poi_match_index m ON m.rowid = {_CURRENT_ROW.format(listing="picked")}
WHERE s.poi_id IS NOT NULL AND m.bundle_json <> ?
ORDER BY {_FIRST_ROW}
"""

# The providers of a place's listings that were emptied.
_EMPTIED_PROVIDERS = f"""
SELECT DISTINCT s.provider_id FROM poi_sources s
JOIN poi_match_index m ON m.rowid = {_CURRENT_ROW.format(listing="s")}
WHERE s.poi_id = ? AND m.bundle_json = ?
"""


def _bundle(text: str, provider_id: str, provider_record_id: str) -> dict:
    """The stored bundle, with the two values JSON cannot keep as tuples."""
    bundle = json.loads(text)
    bundle["source_key"] = (provider_id, provider_record_id)
    bundle.setdefault("seen_at", bundle["observed_at"])      # rows written before seen_at existed
    if bundle.get("point") is not None:
        bundle["point"] = tuple(bundle["point"])
    return bundle


class MatchIndex:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    # ---- reading ---------------------------------------------------------------
    def _current(self, sources_sql: str, params: tuple) -> list[tuple[str, dict]]:
        """(poi_id, current bundle) of the listings picked by `sources_sql`,
        a SELECT of (provider_id, provider_record_id) pairs."""
        rows = self.connection.execute(_CURRENT.format(sources=sources_sql),
                                       (*params, EMPTIED))
        return [(row[0], _bundle(row[1], row[2], row[3])) for row in rows]

    def _matching(self, condition: str, params: tuple, test) -> list[tuple[str, dict]]:
        sources = f"SELECT provider_id, provider_record_id FROM poi_match_index WHERE {condition}"
        return [(p, b) for p, b in self._current(sources, params) if test(b)]

    def source_owners(self, source_key) -> set:
        row = self.connection.execute(
            "SELECT poi_id FROM poi_sources WHERE provider_id = ? AND provider_record_id = ?",
            tuple(source_key)).fetchone()
        return {row[0]} if row is not None and row[0] is not None else set()

    def source_current(self, source_key) -> dict | None:
        row = self.connection.execute(
            "SELECT bundle_json, version FROM poi_match_index "
            "WHERE provider_id = ? AND provider_record_id = ? "
            "ORDER BY version DESC, rowid DESC LIMIT 1", tuple(source_key)).fetchone()
        if row is None:
            return None
        if row[0] == EMPTIED:
            return emptied_bundle(tuple(source_key), row[1])
        return _bundle(row[0], *source_key)

    def fallback_key_sources(self, fallback_key) -> list:
        rows = self.connection.execute(
            "SELECT m.provider_id, m.provider_record_id, s.poi_id, MIN(m.rowid) AS first_row "
            "FROM poi_match_index m JOIN poi_sources s USING (provider_id, provider_record_id) "
            "WHERE m.fallback_key = ? AND s.poi_id IS NOT NULL "
            "GROUP BY m.provider_id, m.provider_record_id ORDER BY first_row", (fallback_key,))
        return [((row[0], row[1]), row[2]) for row in rows]

    def bundles_near(self, point, radius_m) -> list:
        lat, lon = point
        dlat = math.degrees(radius_m / EARTH_RADIUS_M) * 1.01
        dlon = dlat / max(math.cos(math.radians(lat)), 1e-6)
        return self._matching(
            "latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?",
            (lat - dlat, lat + dlat, lon - dlon, lon + dlon),
            lambda b: b["point"] is not None and haversine_m(point, b["point"]) <= radius_m)

    def bundles_by_name(self, exact_key, token_key) -> list:
        return self._matching("exact_name_key = ? OR token_name_key = ?", (exact_key, token_key),
                              lambda b: same_name(b, exact_key, token_key))

    def bundles_by_address(self, house_number, street) -> list:
        return self._matching("street IS ? AND house_number IS ?", (street, house_number),
                              lambda b: same_house_and_street(b, house_number, street))

    def bundles_by_postcode(self, country, postcode) -> list:
        return self._matching("postcode = ?", (postcode,), lambda b: same_postcode(b, country, postcode))

    def bundles_by_phone(self, phone_key) -> list:
        return self._matching("phone_key IS ?", (phone_key,), lambda b: same_phone(b, phone_key))

    def bundles_by_website(self, website_key) -> list:
        return self._matching("website_key = ?", (website_key,), lambda b: same_website(b, website_key))

    def place_bundles(self, poi_id) -> list:
        sources = "SELECT provider_id, provider_record_id FROM poi_sources WHERE poi_id = ?"
        return [b for _, b in self._current(sources, (poi_id,))]

    def place(self, poi_id) -> dict | None:
        row = self.connection.execute(
            "SELECT poi_id, domain, status, possible_duplicate_of FROM pois WHERE poi_id = ?",
            (poi_id,)).fetchone()
        if row is None:
            return None
        emptied = {r[0] for r in self.connection.execute(_EMPTIED_PROVIDERS, (poi_id, EMPTIED))}
        return {"poi_id": row[0], "status": row[2], "domains": {row[1]},
                "possible_duplicate_of": row[3], "emptied_providers": emptied}

    def places_by_alias(self, exact_key, token_key) -> list:
        return []

    def alias_hit(self, poi_id, name) -> bool:
        return False

    def is_verified_different(self, poi_id, provider_id, provider_record_id) -> bool:
        return False

    # ---- writing (ingestion only, inside its transaction) ---------------------
    def insert(self, batch_id: str, entry: dict) -> None:
        if not self.connection.in_transaction:
            raise RuntimeError("Repository writes require a caller-owned transaction")
        self.connection.execute(
            "INSERT INTO poi_match_index (batch_id, observation_id, provider_id, provider_record_id, "
            "version, exact_name_key, token_name_key, house_number, street, country, postcode, "
            "phone_key, website_key, latitude, longitude, fallback_key, bundle_json) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (batch_id, entry["observation_id"], entry["provider_id"], entry["provider_record_id"],
             entry["version"], entry["exact_name_key"], entry["token_name_key"], entry["house_number"],
             entry["street"], entry["country"], entry["postcode"], entry["phone_key"],
             entry["website_key"], entry["latitude"], entry["longitude"], entry["fallback_key"],
             json_text(entry["bundle"])))
