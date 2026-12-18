"""SQL operations on caller-owned connections. This module never commits."""

import json
import sqlite3
from datetime import datetime, timezone

from src.models.contracts import POIIngestReceiptV1, POIObservationBatchV1, POIObservationV1, ObservationDecisionV1
# Student A proposal (commit 2): type names for the new write methods only.
from typing import TYPE_CHECKING
if TYPE_CHECKING:
    from src.models.resolution import MatchIndexEntry, MergeAuditRecord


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

    # Student A proposal (commit 2): status and possible_duplicate_of added,
    # with defaults so existing calls are unchanged. See
    # docs/student-a-proposals.md, change 2.
    def insert_poi(self, poi_id: str, domain: str, observation: POIObservationV1,
                   status: str = "normal", possible_duplicate_of: str | None = None) -> None:
        self._writing()
        # Seed within the transaction; rebuild from all live evidence before commit.
        self.connection.execute(
            "INSERT INTO pois (poi_id, domain, canonical_name, status, possible_duplicate_of) "
            "VALUES (?, ?, ?, ?, ?)",
            (poi_id, domain, observation.name, status, possible_duplicate_of),
        )

    # Student A proposal (commit 2): read a place's status. See change 2.
    def poi_status(self, poi_id: str) -> str | None:
        row = self.connection.execute("SELECT status FROM pois WHERE poi_id = ?", (poi_id,)).fetchone()
        return row[0] if row is not None else None

    def audit_exists(self, audit_id: str) -> bool:
        return self.connection.execute(
            "SELECT 1 FROM poi_merge_audit WHERE audit_id = ?", (audit_id,)).fetchone() is not None

    # Student A proposal (commit 2): write one audit record and one match
    # index row. See docs/student-a-proposals.md, changes 4 and 5.
    def insert_audit(self, batch_id: str, decision: str, audit: "MergeAuditRecord", at: datetime) -> None:
        self._writing()
        self.connection.execute(
            "INSERT INTO poi_merge_audit (audit_id, batch_id, observation_id, poi_id, decision, outcome, "
            "rule_id, reason_code, candidate_poi_ids_json, policy_version, decision_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (audit.merge_audit_id, batch_id, audit.observation_id, audit.poi_id, decision, audit.outcome,
             audit.rule_id, audit.reason_code, json_text(audit.candidate_poi_ids), audit.policy_version,
             json_text(audit.decision_json), timestamp(at)),
        )

    def insert_match_index(self, batch_id: str, entry: "MatchIndexEntry") -> None:
        from src.db.match_index import MatchIndex
        MatchIndex(self.connection).insert(batch_id, entry.model_dump(mode="json"))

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
        # Student A proposal (commit 2): the matching lookups (MatchingView).
        from src.db.match_index import MatchIndex
        self._matching = MatchIndex(repository.connection)

    def source_poi(self, provider_id: str, provider_record_id: str) -> str | None:
        return self._repository.source_poi(provider_id, provider_record_id)

    def poi_domain(self, poi_id: str) -> str | None:
        return self._repository.poi_domain(poi_id)

    # Student A proposal (commit 2): read-only lookups for the staged resolver
    # (src.models.resolution.MatchingView), answered from the match index.
    # See docs/student-a-proposals.md, change 5.
    def source_owners(self, source_key) -> set:
        return self._matching.source_owners(source_key)

    def source_current(self, source_key) -> dict | None:
        return self._matching.source_current(source_key)

    def fallback_key_sources(self, fallback_key) -> list:
        return self._matching.fallback_key_sources(fallback_key)

    def bundles_near(self, point, radius_m) -> list:
        return self._matching.bundles_near(point, radius_m)

    def bundles_by_name(self, exact_key, token_key) -> list:
        return self._matching.bundles_by_name(exact_key, token_key)

    def bundles_by_address(self, house_number, street) -> list:
        return self._matching.bundles_by_address(house_number, street)

    def bundles_by_postcode(self, country, postcode) -> list:
        return self._matching.bundles_by_postcode(country, postcode)

    def bundles_by_phone(self, phone_key) -> list:
        return self._matching.bundles_by_phone(phone_key)

    def bundles_by_website(self, website_key) -> list:
        return self._matching.bundles_by_website(website_key)

    def place_bundles(self, poi_id) -> list:
        return self._matching.place_bundles(poi_id)

    def place(self, poi_id) -> dict | None:
        return self._matching.place(poi_id)

    def places_by_alias(self, exact_key, token_key) -> list:
        return self._matching.places_by_alias(exact_key, token_key)

    def alias_hit(self, poi_id, name) -> bool:
        return self._matching.alias_hit(poi_id, name)

    def is_verified_different(self, poi_id, provider_id, provider_record_id) -> bool:
        return self._matching.is_verified_different(poi_id, provider_id, provider_record_id)
