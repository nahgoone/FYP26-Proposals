"""Live evidence projection and explicit, transactional expiry cleanup."""

import json
from datetime import datetime, timezone
from pathlib import Path

from src.db.connection import db_connection
from src.db.migrations import require_current_schema
from src.db.repository import Repository, json_text, timestamp


def project_live_fields(rows: list[dict]) -> dict | None:
    """Rows must be ordered newest first, with a stable batch/observation tie-break."""
    if not rows:
        return None
    fields = ("name", "address", "phone", "coordinates", "categories", "url", "rating", "reviews_count", "price_level")
    selected: dict = {field: None for field in fields}
    selected["categories"] = []
    provenance: dict[str, list[str]] = {}
    for row in rows:
        present = set(json.loads(row["field_presence_json"])) | {"name"}
        for field in fields:
            if field in provenance or field not in present:
                continue
            if field == "coordinates":
                value = {"latitude": row["latitude"], "longitude": row["longitude"]} if row["latitude"] is not None else None
            elif field == "categories":
                value = json.loads(row["categories_json"])
            else:
                value = row[field]
            if value is None or value == "" or value == []:
                continue
            # Never expose unnormalized values on the future search boundary.
            if field == "rating" and not 0 <= value <= 5:
                continue
            if field == "price_level" and not 0 <= value <= 4:
                continue
            selected[field] = value
            provenance[field] = [row["observation_id"]]
    selected["field_provenance"] = provenance
    return selected


def refresh_canonical(repository: Repository, poi_ids: set[str], now: datetime) -> None:
    repository._writing()
    for poi_id in sorted(poi_ids):
        values = project_live_fields(repository.live_evidence(now, poi_id))
        if values is None:
            # Expired evidence remains until explicit cleanup; do not break its FK.
            continue
        coordinates = values["coordinates"]
        repository.connection.execute(
            "UPDATE pois SET canonical_name=?, canonical_address=?, canonical_phone=?, "
            "latitude=?, longitude=?, categories_json=? WHERE poi_id=?",
            (values["name"], values["address"], values["phone"],
             coordinates["latitude"] if coordinates else None,
             coordinates["longitude"] if coordinates else None,
             json_text(values["categories"]), poi_id),
        )


def purge_expired(db_path: str | Path | None = None, *, now: datetime | None = None) -> dict[str, int]:
    """Delete expired evidence in FK order, then rebuild caches and retire receipts."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Cleanup time must include a timezone")
    now = now.astimezone(timezone.utc)
    with db_connection(db_path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        require_current_schema(connection)
        repository = Repository(connection)
        at = timestamp(now)
        expired = "SELECT batch_id, observation_id FROM poi_observations WHERE expires_at IS NOT NULL AND wp6_utc_timestamp(expires_at)<=?"
        # Student A proposal (commit 2): match index rows hold names and
        # addresses, so they go with their observation, before it (foreign
        # key). Audit records are kept: they hold IDs only. See change 5.
        connection.execute(
            "DELETE FROM poi_match_index WHERE (batch_id, observation_id) IN (" + expired + ")", (at,),
        )
        decisions = connection.execute(
            "DELETE FROM observation_decisions WHERE (batch_id, observation_id) IN (" + expired + ")", (at,),
        ).rowcount
        observations = connection.execute(
            "DELETE FROM poi_observations WHERE expires_at IS NOT NULL AND wp6_utc_timestamp(expires_at)<=?", (at,),
        ).rowcount
        # Preserve a source mapping only while that exact source has live assigned evidence.
        # Student A proposal (commit 2): an "ambiguous" decision that selects
        # its unresolved place also keeps the mapping; otherwise cleanup would
        # cut an unresolved place off from its listing while its record is
        # still live. See change 2.
        # Original: ... AND d.decision NOT IN ('ambiguous','rejected'))
        connection.execute(
            "UPDATE poi_sources SET poi_id=NULL WHERE poi_id IS NOT NULL AND NOT EXISTS ("
            "SELECT 1 FROM poi_observations o JOIN observation_decisions d USING(batch_id, observation_id) "
            "WHERE o.provider_id=poi_sources.provider_id AND o.provider_record_id=poi_sources.provider_record_id "
            "AND d.poi_id=poi_sources.poi_id AND d.decision <> 'rejected')"
        )
        ids = {row[0] for row in connection.execute("SELECT poi_id FROM pois")}
        refresh_canonical(repository, ids, now)
        pois = connection.execute(
            "DELETE FROM pois WHERE NOT EXISTS (SELECT 1 FROM observation_decisions d WHERE d.poi_id=pois.poi_id) "
            "AND NOT EXISTS (SELECT 1 FROM poi_sources s WHERE s.poi_id=pois.poi_id)"
        ).rowcount
        sources = connection.execute(
            "DELETE FROM poi_sources WHERE NOT EXISTS (SELECT 1 FROM poi_observations o "
            "WHERE o.provider_id=poi_sources.provider_id AND o.provider_record_id=poi_sources.provider_record_id)"
        ).rowcount
        receipts = connection.execute(
            "DELETE FROM receipts WHERE replay_until IS NOT NULL AND wp6_utc_timestamp(replay_until)<=? "
            "AND NOT EXISTS (SELECT 1 FROM poi_observations o WHERE o.batch_id=receipts.batch_id)", (at,),
        ).rowcount
        return {"deleted_observations": observations, "deleted_decisions": decisions,
                "deleted_sources": sources, "deleted_pois": pois, "deleted_receipts": receipts}
