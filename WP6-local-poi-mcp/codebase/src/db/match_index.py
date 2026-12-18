"""Student A proposal (commit 2): SQL for the match index and the matching lookups.

The staged resolver (src/resolution/staged/) asks storage the read-only
questions listed in src.models.resolution.MatchingView. This module answers
them from the poi_match_index table on a caller-owned connection, and writes
the index rows that ingestion takes from the plan. It never commits.

Each poi_match_index row belongs to one stored observation and holds the
cleaned keys and the cleaned copy ("bundle") of its listing's newest version
at that time. A listing's *current* bundle is the row with the highest
version (the newest row on a tie). Results come back in the order each
listing was first stored, which is the order the in-memory index uses, so the
matching makes the same decisions with either.

Searches first narrow the rows with the indexed key columns, then check the
listing's current bundle with the same test the in-memory index uses
(src.resolution.staged.lookups), because an older version may share a key
that the current one no longer has.

Trusted other names and verified-different pairs (Match Guide Part A 9.1 and
9.4) have no table yet: no provider sends them. Those lookups return nothing.

See docs/student-a-proposals.md, change 5.
"""

import json
import math
import sqlite3

from src.db.repository import json_text
from src.resolution.staged.cleaning import haversine_m
from src.resolution.staged.lookups import (same_house_and_street, same_name, same_phone,
                                           same_postcode, same_website)

EARTH_RADIUS_M = 6_371_008.8

# The listings, in first-stored order, each with its current row's bundle and place.
_CURRENT = """
WITH firsts AS (
    SELECT provider_id, provider_record_id, MIN(rowid) AS first_row
    FROM poi_match_index GROUP BY provider_id, provider_record_id
), ranked AS (
    SELECT m.provider_id, m.provider_record_id, m.bundle_json,
           ROW_NUMBER() OVER (PARTITION BY m.provider_id, m.provider_record_id
                              ORDER BY m.version DESC, m.rowid DESC) AS pick
    FROM poi_match_index m
)
SELECT s.poi_id, r.bundle_json, r.provider_id, r.provider_record_id
FROM ranked r
JOIN firsts f USING (provider_id, provider_record_id)
JOIN poi_sources s USING (provider_id, provider_record_id)
WHERE r.pick = 1 AND s.poi_id IS NOT NULL {where}
ORDER BY f.first_row
"""


def _bundle(text: str, provider_id: str, provider_record_id: str) -> dict:
    """The stored bundle, with the two values JSON cannot keep as tuples."""
    bundle = json.loads(text)
    bundle["source_key"] = (provider_id, provider_record_id)
    if bundle.get("point") is not None:
        bundle["point"] = tuple(bundle["point"])
    return bundle


class MatchIndex:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    # ---- reading ---------------------------------------------------------------
    def _current(self, sources_sql: str = "", params: tuple = ()) -> list[tuple[str, dict]]:
        """(poi_id, current bundle) of the listings picked by `sources_sql`,
        a SELECT of (provider_id, provider_record_id) pairs; all listings if empty."""
        where = ""
        if sources_sql:
            where = f"AND (r.provider_id, r.provider_record_id) IN ({sources_sql})"
        rows = self.connection.execute(_CURRENT.format(where=where), params)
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
            "SELECT bundle_json FROM poi_match_index WHERE provider_id = ? AND provider_record_id = ? "
            "ORDER BY version DESC, rowid DESC LIMIT 1", tuple(source_key)).fetchone()
        return _bundle(row[0], *source_key) if row is not None else None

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
        return {"poi_id": row[0], "status": row[2], "domains": {row[1]},
                "possible_duplicate_of": row[3]}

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
