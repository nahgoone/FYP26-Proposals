"""SQL operations on caller-owned connections. This module never commits."""

import json
import sqlite3
from datetime import datetime, timezone

from src.models.contracts import POIIngestReceiptV1, POIObservationBatchV1, POIObservationV1, ObservationDecisionV1


def json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _utc_timestamp(value: str | None) -> str | None:
    """Normalize legacy ISO representations without SQLite's millisecond rounding."""
    if value is None:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("Stored timestamps must include a timezone")
    return timestamp(parsed)


class Repository:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        connection.create_function("wp6_utc_timestamp", 1, _utc_timestamp, deterministic=True)

    def _writing(self) -> None:
        if not self.connection.in_transaction:
            raise RuntimeError("Repository writes require a caller-owned transaction")

    def receipt(self, batch_id: str) -> dict | None:
        row = self.connection.execute("SELECT * FROM receipts WHERE batch_id = ?", (batch_id,)).fetchone()
        return dict(row) if row is not None else None

    def source_poi(self, provider_id: str, provider_record_id: str) -> str | None:
        row = self.connection.execute(
            "SELECT poi_id FROM poi_sources WHERE provider_id = ? AND provider_record_id = ?",
            (provider_id, provider_record_id),
        ).fetchone()
        return row[0] if row is not None else None

    def poi_domain(self, poi_id: str) -> str | None:
        row = self.connection.execute("SELECT domain FROM pois WHERE poi_id = ?", (poi_id,)).fetchone()
        return row[0] if row is not None else None

    def insert_poi(self, poi_id: str, domain: str, observation: POIObservationV1) -> None:
        self._writing()
        # Seed within the transaction; rebuild from all live evidence before commit.
        self.connection.execute(
            "INSERT INTO pois (poi_id, domain, canonical_name) VALUES (?, ?, ?)",
            (poi_id, domain, observation.name),
        )

    def map_source(self, provider_id: str, record_id: str, poi_id: str | None) -> None:
        self._writing()
        existing = self.source_poi(provider_id, record_id)
        if existing is not None and poi_id is not None and existing != poi_id:
            raise ValueError("Existing source mappings cannot be reassigned")
        self.connection.execute(
            "INSERT INTO poi_sources (provider_id, provider_record_id, poi_id) VALUES (?, ?, ?) "
            "ON CONFLICT(provider_id, provider_record_id) DO UPDATE SET "
            "poi_id = COALESCE(poi_sources.poi_id, excluded.poi_id)",
            (provider_id, record_id, poi_id),
        )

    def insert_receipt(self, batch: POIObservationBatchV1, receipt: POIIngestReceiptV1,
                       input_hash: str, replay_until: datetime | None) -> None:
        self._writing()
        context = batch.query_context.model_dump(mode="json", exclude={"location_text"})
        data = receipt.model_dump(mode="json")
        self.connection.execute(
            "INSERT INTO receipts (batch_id, input_schema_version, receipt_schema_version, "
            "request_id, captured_at, query_context_json, provider_errors_json, status, counts_json, "
            "warnings_json, errors_json, committed_at, input_hash, receipt_json, replay_until) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (batch.batch_id, batch.schema_version, receipt.schema_version, batch.request_id,
             timestamp(batch.captured_at), json_text(context),
             json_text([{"code": "PROVIDER_ERROR", "count": len(batch.provider_errors)}] if batch.provider_errors else []),
             receipt.status, json_text(data["counts"]), json_text(data["warnings"]),
             json_text(data["errors"]), timestamp(receipt.committed_at), input_hash,
             json_text({key: value for key, value in data.items() if key != "idempotent_replay"}),
             timestamp(replay_until) if replay_until is not None else None),
        )

    def insert_observation(self, batch_id: str, observation: POIObservationV1) -> None:
        self._writing()
        row = observation.model_dump(mode="json")
        coordinates = row.pop("coordinates")
        row.update(batch_id=batch_id,
                   observed_at=timestamp(observation.observed_at),
                   expires_at=timestamp(observation.expires_at) if observation.expires_at is not None else None,
                   latitude=coordinates["latitude"] if coordinates else None,
                   longitude=coordinates["longitude"] if coordinates else None)
        for field in ("categories", "field_presence", "extensions"):
            row[field + "_json"] = json_text(row.pop(field))
        # Column names are fixed model fields, never user-supplied identifiers.
        columns = ", ".join(row)
        self.connection.execute(
            f"INSERT INTO poi_observations ({columns}) VALUES ({', '.join('?' for _ in row)})",
            tuple(row.values()),
        )

    def insert_decision(self, batch_id: str, decision: ObservationDecisionV1) -> None:
        self._writing()
        self.connection.execute(
            "INSERT INTO observation_decisions "
            "(batch_id, observation_id, poi_id, decision, confidence, merge_audit_id) VALUES (?, ?, ?, ?, ?, ?)",
            (batch_id, decision.observation_id, decision.poi_id, decision.decision,
             decision.confidence, decision.merge_audit_id),
        )

    def live_evidence(self, now: datetime, poi_id: str | None = None) -> list[dict]:
        sql = (
            "SELECT o.*, d.poi_id, p.domain FROM poi_observations o "
            "JOIN observation_decisions d USING (batch_id, observation_id) "
            "JOIN pois p ON p.poi_id = d.poi_id "
            "WHERE (o.expires_at IS NULL OR wp6_utc_timestamp(o.expires_at) > ?) "
            "AND d.decision NOT IN ('ambiguous', 'rejected')"
        )
        params: list[object] = [timestamp(now)]
        if poi_id is not None:
            sql += " AND d.poi_id = ?"
            params.append(poi_id)
        sql += " ORDER BY wp6_utc_timestamp(o.observed_at) DESC, o.batch_id DESC, o.observation_id DESC"
        return [dict(row) for row in self.connection.execute(sql, params)]


class ResolverView:
    """Read-only resolver interface; does not expose repository write methods."""

    def __init__(self, repository: Repository):
        self._repository = repository

    def source_poi(self, provider_id: str, provider_record_id: str) -> str | None:
        return self._repository.source_poi(provider_id, provider_record_id)

    def poi_domain(self, poi_id: str) -> str | None:
        return self._repository.poi_domain(poi_id)
