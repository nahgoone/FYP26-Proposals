"""Validate, resolve and persist a complete observation batch atomically."""

# Matching handoff: Kovan's Resolver can be supplied through resolver=.
# Ingestion retains ownership of plan validation, replay protection,
# transactions and persistence.

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from pydantic import ValidationError

from src.db.connection import db_connection
from src.db.migrations import require_current_schema
from src.db.repository import Repository, ResolverView, json_text
from src.models.contracts import (
    IngestCountsV1,
    POIIngestReceiptV1,
    POIObservationBatchV1,
)
from src.models.resolution import ResolutionPlan, Resolver
from src.resolution import SourceIdentityResolver
from src.db.retention import refresh_canonical

MAX_INPUT_BYTES = 2 * 1024 * 1024
MAX_OBSERVATIONS = 1000
REPLAY_DAYS = 90


class IngestionRejected(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _receipt(
    batch_id: str, count: int, code: str, message: str, *, failed: bool = False
) -> POIIngestReceiptV1:
    if not isinstance(batch_id, str) or not batch_id.strip() or len(batch_id) > 256:
        batch_id = "unavailable"
    return POIIngestReceiptV1(
        schema_version="poi-ingest-receipt/1.0",
        batch_id=batch_id,
        status="failed" if failed else "rejected",
        idempotent_replay=False,
        counts=IngestCountsV1(
            received=count,
            inserted_observations=0,
            updated_observations=0,
            created_entities=0,
            linked_to_existing=0,
            ambiguous=0,
            rejected=0 if failed else count,
        ),
        assignments=[],
        committed_at=None,
        errors=[{"code": code, "message": message, "retryable": failed}],
    )


def _validate_plan(
    batch: POIObservationBatchV1, plan: ResolutionPlan, repository: Repository
) -> None:
    expected = {observation.observation_id for observation in batch.observations}
    actual = [assignment.observation_id for assignment in plan.assignments]
    if len(actual) != len(set(actual)) or set(actual) != expected:
        raise ValueError("Resolution plan must cover each observation exactly once")
    new_ids = [poi.poi_id for poi in plan.new_pois]
    if len(new_ids) != len(set(new_ids)):
        raise ValueError("Duplicate new POI identifiers")
    new_domains = {poi.poi_id: poi.domain for poi in plan.new_pois}
    # Student A proposal (commit 2): new places carry a status. See change 2.
    new_status = {poi.poi_id: poi.status for poi in plan.new_pois}
    if any(
        poi.domain != batch.query_context.domain
        or repository.poi_domain(poi.poi_id) is not None
        for poi in plan.new_pois
    ):
        raise ValueError("Invalid new POI domain or identifier")
    used = set()
    mapping = {
        observation.observation_id: observation for observation in batch.observations
    }
    source_choices: dict[tuple[str, str], str] = {}
    # Student A proposal (commit 2): audit records. Each merge_audit_id must
    # name exactly one audit record of this plan, for the same observation and
    # place, and every audit record must be used. See change 4.
    # Original: any merge_audit_id was refused ("Merge auditing is not
    # supported by this schema").
    audits = {audit.merge_audit_id: audit for audit in plan.audits}
    if len(audits) != len(plan.audits):
        raise ValueError("Duplicate audit identifiers")
    if any(len(audit_id) > 256 for audit_id in audits):
        raise ValueError("Audit identifier exceeds the length limit")
    if any(repository.audit_exists(audit_id) for audit_id in audits):
        raise ValueError("Audit identifier already stored")
    audit_ids = [a.merge_audit_id for a in plan.assignments if a.merge_audit_id is not None]
    if len(audit_ids) != len(set(audit_ids)) or set(audit_ids) != set(audits):
        raise ValueError("Each audit record must belong to exactly one decision")
    for assignment in plan.assignments:
        if assignment.poi_id is not None and len(assignment.poi_id) > 256:
            raise ValueError("POI identifier exceeds the length limit")
        if assignment.merge_audit_id is not None:
            audit = audits[assignment.merge_audit_id]
            if (audit.observation_id, audit.poi_id) != (assignment.observation_id, assignment.poi_id):
                raise ValueError("Audit record does not match its decision")
        # Student A proposal (commit 2): an "ambiguous" decision may select a
        # place only if that place is unresolved (new in this plan or already
        # stored); "rejected" still selects none. See change 2.
        # Original: both "ambiguous" and "rejected" were required to select none.
        if assignment.decision == "rejected" or (
            assignment.decision == "ambiguous" and assignment.poi_id is None
        ):
            if assignment.poi_id is not None:
                raise ValueError("Unresolved decisions cannot select a POI")
            continue
        if assignment.decision == "ambiguous" and (
            new_status.get(assignment.poi_id) or repository.poi_status(assignment.poi_id)
        ) != "unresolved":
            raise ValueError("Ambiguous decisions may only select an unresolved POI")
        if assignment.poi_id is None:
            raise ValueError("Resolved decisions require a POI")
        domain = new_domains.get(assignment.poi_id) or repository.poi_domain(
            assignment.poi_id
        )
        # Student A proposal (commit 2), WAITING FOR THE SUPERVISOR'S
        # CONFIRMATION: a decision may select a stored place of another domain
        # (the same real place found by a hotel and an attraction search, for
        # example). New places still get this batch's domain (checked above),
        # and a place keeps its first domain. See change 3.
        # Original: if domain != batch.query_context.domain:
        #     raise ValueError("Resolution must select a POI in this domain")
        if domain is None:
            raise ValueError("Resolution must select an existing or new POI")
        used.add(assignment.poi_id)
        observation = mapping[assignment.observation_id]
        key = observation.provider_id, observation.provider_record_id
        existing = repository.source_poi(*key)
        if existing is not None and existing != assignment.poi_id:
            raise ValueError("Source identity reassignment is not allowed")
        if key in source_choices and source_choices[key] != assignment.poi_id:
            raise ValueError("One source identity cannot select multiple POIs")
        source_choices[key] = assignment.poi_id
    if not set(new_ids) <= used:
        raise ValueError("New POIs must be supported by assigned observations")
    # Student A proposal (commit 2): match index entries. At most one per
    # observation of this batch, with that observation's listing and the place
    # its decision selected. See change 5.
    entries = [entry.observation_id for entry in plan.match_index]
    if len(entries) != len(set(entries)):
        raise ValueError("One match index entry per observation")
    chosen = {a.observation_id: a.poi_id for a in plan.assignments}
    for entry in plan.match_index:
        observation = mapping.get(entry.observation_id)
        if observation is None or (entry.provider_id, entry.provider_record_id) != (
            observation.provider_id, observation.provider_record_id
        ) or entry.source_key != [entry.provider_id, entry.provider_record_id]:
            raise ValueError("Match index entry does not match its observation")
        if chosen[entry.observation_id] is None or entry.poi_id != chosen[entry.observation_id]:
            raise ValueError("Match index entry does not match its decision")


def ingest_batch(
    payload: str | bytes | dict | POIObservationBatchV1,
    db_path: str | Path | None = None,
    *,
    resolver: Resolver | None = None,
    now: datetime | None = None
) -> POIIngestReceiptV1:
    """Return committed/rejected/failed receipts; failures never persist partial rows."""
    batch_id, received = "unavailable", 0
    try:
        if isinstance(payload, POIObservationBatchV1):
            payload = payload.model_dump(mode="json")
        if isinstance(payload, dict):
            candidate_id = payload.get("batch_id")
            if isinstance(candidate_id, str) and candidate_id.strip():
                batch_id = candidate_id[:256]
            observations = payload.get("observations")
            received = len(observations) if isinstance(observations, list) else 0
            encoded = json_text(payload).encode("utf-8")
        elif isinstance(payload, str):
            encoded = payload.encode("utf-8")
        elif isinstance(payload, bytes):
            encoded = payload
        else:
            raise ValueError("Unsupported payload")
        if len(encoded) > MAX_INPUT_BYTES:
            raise IngestionRejected(
                "INPUT_TOO_LARGE", "Batch input exceeds the size limit."
            )
        decoded = json.loads(encoded)
        if isinstance(decoded, dict):
            candidate_id = decoded.get("batch_id")
            if isinstance(candidate_id, str):
                batch_id = candidate_id
            observations = decoded.get("observations")
            received = len(observations) if isinstance(observations, list) else 0
        if received > MAX_OBSERVATIONS:
            raise IngestionRejected(
                "TOO_MANY_OBSERVATIONS", "Batch contains too many observations."
            )
        batch = POIObservationBatchV1.model_validate_json(encoded)
        batch_id, received = batch.batch_id, len(batch.observations)
        if (
            len(batch_id) > 256
            or len(batch.request_id) > 256
            or any(
                len(o.observation_id) > 256
                or len(o.provider_id) > 128
                or len(o.provider_record_id) > 256
                or len(o.tool_name) > 128
                for o in batch.observations
            )
        ):
            raise IngestionRejected(
                "IDENTIFIER_TOO_LONG",
                "A batch or source identifier exceeds the length limit.",
            )
        if received > MAX_OBSERVATIONS:
            raise IngestionRejected(
                "TOO_MANY_OBSERVATIONS", "Batch contains too many observations."
            )
        if batch.query_context.domain not in {"restaurant", "hotel", "attraction"}:
            raise IngestionRejected("INVALID_DOMAIN", "Only POI domains are accepted.")
        if batch.within_batch_links:
            raise IngestionRejected(
                "UNSUPPORTED_LINKS", "Within-batch link semantics are not implemented."
            )
        if any(
            o.provider_id == "local-poi-mcp" or o.tool_name.startswith("local.")
            for o in batch.observations
        ):
            raise IngestionRejected(
                "SELF_INGEST_FORBIDDEN", "Local search results cannot be ingested."
            )
    except IngestionRejected as exc:
        return _receipt(batch_id, received, exc.code, str(exc))
    except (ValidationError, ValueError, TypeError, UnicodeError, OverflowError):
        return _receipt(
            batch_id,
            received,
            "INVALID_BATCH",
            "Batch validation failed; no observations were stored.",
        )

    at = now or datetime.now(timezone.utc)
    if at.tzinfo is None or at.utcoffset() is None:
        return _receipt(
            batch_id,
            received,
            "INVALID_TIME",
            "Ingestion time must include a timezone.",
        )
    at = at.astimezone(timezone.utc)
    digest = (
        "sha256:"
        + hashlib.sha256(
            json_text(batch.model_dump(mode="json")).encode("utf-8")
        ).hexdigest()
    )
    try:
        with db_connection(db_path) as connection:
            connection.execute("BEGIN IMMEDIATE")
            require_current_schema(connection)
            repository = Repository(connection)
            old = repository.receipt(batch.batch_id)
            if old is not None:
                if not old["input_hash"] or not old["receipt_json"]:
                    raise IngestionRejected(
                        "LEGACY_BATCH_UNVERIFIABLE",
                        "Existing batch cannot be safely replayed.",
                    )
                if old["input_hash"] != digest:
                    raise IngestionRejected(
                        "BATCH_ID_CONFLICT",
                        "Batch ID was already committed with different content.",
                    )
                return POIIngestReceiptV1.model_validate(
                    {**json.loads(old["receipt_json"]), "idempotent_replay": True}
                )

            try:
                raw_plan = (resolver or SourceIdentityResolver()).resolve(
                    batch, ResolverView(repository)
                )
                plan = ResolutionPlan.model_validate(
                    raw_plan.model_dump(mode="json")
                    if isinstance(raw_plan, ResolutionPlan)
                    else raw_plan
                )
                _validate_plan(batch, plan, repository)
            except (ValueError, TypeError, ValidationError) as exc:
                raise IngestionRejected(
                    "INVALID_RESOLUTION",
                    "Resolver returned an inconsistent decision plan.",
                ) from exc
            assignments_by_id = {a.observation_id: a for a in plan.assignments}
            assignments = [
                assignments_by_id[o.observation_id] for o in batch.observations
            ]
            new_ids = {poi.poi_id for poi in plan.new_pois}
            for poi in plan.new_pois:
                seed = next(
                    o
                    for o in batch.observations
                    if assignments_by_id[o.observation_id].poi_id == poi.poi_id
                )
                # Student A proposal (commit 2): status and possible duplicate.
                # Original: repository.insert_poi(poi.poi_id, poi.domain, seed)
                repository.insert_poi(poi.poi_id, poi.domain, seed, poi.status,
                                      poi.possible_duplicate_of)
            counts = IngestCountsV1(
                received=received,
                inserted_observations=received,
                updated_observations=0,
                created_entities=len(new_ids),
                # Student A proposal (commit 2): an "ambiguous" decision that
                # selects a stored unresolved place is not counted as linked.
                # Original: a.poi_id is not None and a.poi_id not in new_ids
                linked_to_existing=sum(
                    a.poi_id is not None and a.poi_id not in new_ids
                    and a.decision != "ambiguous"
                    for a in assignments
                ),
                ambiguous=sum(a.decision == "ambiguous" for a in assignments),
                rejected=sum(a.decision == "rejected" for a in assignments),
            )
            warnings = []
            if batch.provider_errors:
                warnings.append(
                    {
                        "code": "PROVIDER_ERRORS_RECORDED",
                        "count": len(batch.provider_errors),
                    }
                )
            if any(
                o.expires_at is not None and o.expires_at <= at
                for o in batch.observations
            ):
                warnings.append(
                    {
                        "code": "EXPIRED_EVIDENCE",
                        "message": "Expired observations are excluded from live evidence.",
                    }
                )
            receipt = POIIngestReceiptV1(
                schema_version="poi-ingest-receipt/1.0",
                batch_id=batch.batch_id,
                status="committed",
                idempotent_replay=False,
                counts=counts,
                assignments=assignments,
                warnings=warnings,
                errors=[],
                committed_at=at,
            )
            replay_until = max(
                [at + timedelta(days=REPLAY_DAYS)]
                + [o.expires_at for o in batch.observations if o.expires_at is not None]
            )
            if any(o.expires_at is None for o in batch.observations):
                replay_until = None
            repository.insert_receipt(batch, receipt, digest, replay_until)
            # Student A proposal (commit 2): audit records first, because each
            # decision refers to its audit record. See change 4.
            audits = {audit.merge_audit_id: audit for audit in plan.audits}
            for assignment in assignments:
                if assignment.merge_audit_id is not None:
                    repository.insert_audit(batch.batch_id, assignment.decision,
                                            audits[assignment.merge_audit_id], at)
            for observation, assignment in zip(batch.observations, assignments):
                repository.map_source(
                    observation.provider_id,
                    observation.provider_record_id,
                    assignment.poi_id,
                )
                repository.insert_observation(batch.batch_id, observation)
                repository.insert_decision(batch.batch_id, assignment)
            # Student A proposal (commit 2): match index rows, after their
            # observations. See change 5.
            for entry in plan.match_index:
                repository.insert_match_index(batch.batch_id, entry)
            refresh_canonical(
                repository, {a.poi_id for a in assignments if a.poi_id is not None}, at
            )
            return receipt
    except IngestionRejected as exc:
        return _receipt(batch_id, received, exc.code, str(exc))
    except sqlite3.OperationalError:
        return _receipt(
            batch_id,
            received,
            "DB_UNAVAILABLE",
            "Database is unavailable or busy.",
            failed=True,
        )
    except sqlite3.DatabaseError:
        return _receipt(
            batch_id,
            received,
            "STORAGE_FAILED",
            "The batch could not be stored.",
            failed=True,
        )
    except RuntimeError:
        return _receipt(
            batch_id,
            received,
            "SCHEMA_OR_RESOLVER_ERROR",
            "Database schema or resolver is not ready.",
            failed=True,
        )
    except Exception:
        return _receipt(
            batch_id,
            received,
            "INGESTION_FAILED",
            "Ingestion failed; no batch changes were committed.",
            failed=True,
        )
