"""Bounded local-search baseline. Ranking can be replaced without changing MCP."""

# TODO(Kovan): Develop and evaluate retrieval and ranking beyond the current literal-token matching and deterministic ranking baseline.
# Preserve the agreed filters, live-evidence rules, source provenance, read-only access, response contract and bounded search behaviour.

import hashlib
import json
import math
import sqlite3
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit
from uuid import uuid4

from src.db.connection import connect_readonly
from src.db.migrations import require_current_schema
from src.db.repository import Repository, json_text, timestamp
from src.models.search import (
    LocalPOIItemV1,
    LocalPOISearchV1,
    SearchDiagnosticsV1,
    SearchLocalPOIsInput,
)
from src.db.retention import project_live_fields

MAX_CANDIDATES = 5000
MAX_EVIDENCE_ROWS = 20000
MAX_EVIDENCE_BYTES = 8 * 1024 * 1024
QUERY_SECONDS = 2.0
MAX_PAYLOAD_BYTES = 48 * 1024
MAX_TOOL_RESULT_BYTES = 128 * 1024


class SearchFailure(Exception):
    def __init__(self, code: str, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.code, self.retryable = code, retryable


def _check_deadline(deadline: float) -> None:
    if monotonic() >= deadline:
        raise SearchFailure(
            "DEADLINE_EXCEEDED",
            "Local search exceeded its time budget.",
            retryable=True,
        )


def _distance(
    latitude: float, longitude: float, other_lat: float, other_lon: float
) -> float:
    lat1, lat2 = math.radians(latitude), math.radians(other_lat)
    dlat, dlon = lat2 - lat1, math.radians(other_lon - longitude)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    )
    return (
        6371008.8
        * 2
        * math.atan2(math.sqrt(min(1.0, max(0.0, a))), math.sqrt(max(0.0, 1 - a)))
    )


def _source_ref(row: dict) -> str:
    # Observation IDs recur across batches: the returned identifier must cover both parts.
    identity = json_text([row["batch_id"], row["observation_id"]]).encode("utf-8")
    return "obs_" + hashlib.sha256(identity).hexdigest()


def _display_fields(rows: list[dict], warnings: set[str]) -> dict:
    projected_rows = [{**row, "observation_id": _source_ref(row)} for row in rows]
    fields = project_live_fields(projected_rows)
    for field, bound in (("name", 300), ("address", 500), ("phone", 80)):
        value = fields[field]
        if value is not None:
            value = value.strip()
            fields[field] = value or None
            if not value:
                fields["field_provenance"].pop(field, None)
        if value is not None and len(value) > bound:
            fields[field] = value[:bound]
            warnings.add("DISPLAY_FIELDS_TRUNCATED")
    categories = list(
        dict.fromkeys(value.strip() for value in fields["categories"] if value.strip())
    )
    if len(categories) > 32 or any(len(value) > 100 for value in categories):
        warnings.add("DISPLAY_FIELDS_TRUNCATED")
    fields["categories"] = [value[:100] for value in categories[:32]]
    url = fields["url"]
    if url is not None:
        try:
            parts = urlsplit(url)
            valid = (
                len(url) <= 2048
                and parts.scheme.lower() in {"http", "https"}
                and bool(parts.netloc)
                and parts.username is None
                and parts.password is None
            )
        except ValueError:
            valid = False
        if not valid:
            fields["url"] = None
            fields["field_provenance"].pop("url", None)
            warnings.add("UNUSABLE_URL_OMITTED")
    return fields


def _item(
    poi_id: str,
    rows: list[dict],
    fields: dict,
    distance: float | None,
    reasons: list[str],
    warnings: set[str],
) -> LocalPOIItemV1:
    needed = {ref for refs in fields["field_provenance"].values() for ref in refs}
    refs = []
    # Always include evidence that supplies a returned field, then the newest other evidence.
    for needed_only in (True, False):
        for row in rows:
            reference = _source_ref(row)
            if (reference in needed) != needed_only:
                continue
            if len(refs) == 20:
                break
            refs.append(
                {
                    "provider_id": row["provider_id"],
                    "provider_record_id": row["provider_record_id"],
                    "source_observation_id": reference,
                }
            )
    providers = list(dict.fromkeys(ref["provider_id"] for ref in refs))
    all_providers = sorted({row["provider_id"] for row in rows})
    providers += [provider for provider in all_providers if provider not in providers][
        : 20 - len(providers)
    ]
    if len(rows) > len(refs) or len(all_providers) > len(providers):
        warnings.add("SOURCE_REFERENCES_LIMITED")
    return LocalPOIItemV1(
        poi_id=poi_id,
        status=rows[0]["place_status"],
        **fields,
        distance_m=round(distance, 3) if distance is not None else None,
        source_names=sorted(providers),
        source_refs=refs,
        source_count=len(rows),
        last_seen_at=rows[0]["observed_at"],
        match_reasons=reasons,
    )


def search_local_pois(
    filters: SearchLocalPOIsInput,
    db_path: str | Path | None = None,
    *,
    now: datetime | None = None
) -> LocalPOISearchV1:
    """Search a consistent read-only snapshot. Raises sanitized SearchFailure errors."""
    started = monotonic()
    deadline = started + QUERY_SECONDS
    at = now or datetime.now(timezone.utc)
    if at.tzinfo is None or at.utcoffset() is None:
        raise ValueError("Search time must include a timezone")
    at = at.astimezone(timezone.utc)
    connection = None
    try:
        connection = connect_readonly(db_path, timeout=0.1)
        connection.set_progress_handler(lambda: int(monotonic() >= deadline), 1000)
        connection.execute("BEGIN")
        require_current_schema(connection)
        Repository(
            connection
        )  # Register precise UTC timestamp comparison for legacy rows.
        # Student A proposal (commit 8): places we are not sure about are
        # returned too, with their status (Part A 11.6). See change 6.
        # Original: ... AND d.decision NOT IN ('ambiguous','rejected') "
        sql = (
            "SELECT o.batch_id, o.observation_id, o.provider_id, o.provider_record_id, o.observed_at, "
            "o.name, o.address, o.phone, o.latitude, o.longitude, o.categories_json, o.url, o.rating, "
            "o.reviews_count, o.price_level, o.field_presence_json, d.poi_id, "
            "p.status AS place_status FROM poi_observations o "
            "JOIN observation_decisions d USING (batch_id, observation_id) "
            "JOIN pois p ON p.poi_id=d.poi_id "
            "WHERE p.domain=? AND d.decision <> 'rejected' "
            "AND (o.expires_at IS NULL OR wp6_utc_timestamp(o.expires_at)>?) "
            "AND wp6_utc_timestamp(o.observed_at)<=?"
        )
        params: list = [filters.domain, timestamp(at), timestamp(at)]
        if filters.sources:
            sql += (
                " AND o.provider_id IN (" + ",".join("?" for _ in filters.sources) + ")"
            )
            params.extend(filters.sources)
        if filters.freshness_days is not None:
            sql += " AND wp6_utc_timestamp(o.observed_at)>=?"
            params.append(timestamp(at - timedelta(days=filters.freshness_days)))
        sql += " ORDER BY wp6_utc_timestamp(o.observed_at) DESC, o.batch_id DESC, o.observation_id DESC LIMIT ?"
        params.append(MAX_EVIDENCE_ROWS + 1)
        grouped: dict[str, list[dict]] = defaultdict(list)
        row_count = 0
        evidence_bytes = 0
        for row in connection.execute(sql, params):
            _check_deadline(deadline)
            row_count += 1
            evidence_bytes += sum(
                len(value.encode("utf-8")) for value in row if isinstance(value, str)
            )
            if row_count > MAX_EVIDENCE_ROWS or evidence_bytes > MAX_EVIDENCE_BYTES:
                raise SearchFailure(
                    "DEADLINE_EXCEEDED",
                    "Local search exceeded its work limit; narrow the filters.",
                )
            grouped[row["poi_id"]].append(dict(row))
            if len(grouped) > MAX_CANDIDATES:
                raise SearchFailure(
                    "DEADLINE_EXCEEDED",
                    "Local search exceeded its work limit; narrow the filters.",
                )
        # Release the SQLite read snapshot before Python ranking; rows are now detached copies.
        connection.close()
        connection = None
        tokens = filters.query.casefold().split() if filters.query is not None else []
        matches = []
        warnings: set[str] = set()
        for poi_id, rows in grouped.items():
            _check_deadline(deadline)
            item_warnings: set[str] = set()
            fields = _display_fields(rows, item_warnings)
            searchable = " ".join(
                [fields["name"], fields["address"] or "", *fields["categories"]]
            ).casefold()
            if tokens and not all(token in searchable for token in tokens):
                continue
            if filters.categories and not {
                value.casefold() for value in filters.categories
            } & {value.casefold() for value in fields["categories"]}:
                continue
            if filters.min_rating is not None and (
                fields["rating"] is None or fields["rating"] < filters.min_rating
            ):
                continue
            distance = None
            if filters.center is not None:
                coordinates = fields["coordinates"]
                if coordinates is not None:
                    distance = _distance(
                        filters.center.latitude,
                        filters.center.longitude,
                        coordinates["latitude"],
                        coordinates["longitude"],
                    )
                if filters.radius_m is not None and (
                    distance is None or distance > filters.radius_m
                ):
                    continue
            reasons = []
            for condition, reason in (
                (bool(tokens), "text"),
                (bool(filters.categories), "category"),
                (distance is not None, "distance"),
                (filters.min_rating is not None, "rating"),
                (bool(filters.sources), "source"),
                (filters.freshness_days is not None, "freshness"),
            ):
                if condition:
                    reasons.append(reason)
            name_hits = sum(token in fields["name"].casefold() for token in tokens)
            observed = datetime.fromisoformat(
                rows[0]["observed_at"].replace("Z", "+00:00")
            )
            key = (
                -name_hits,
                distance if distance is not None else math.inf,
                -observed.timestamp(),
                poi_id,
            )
            matches.append(
                (key, poi_id, rows, fields, distance, reasons, item_warnings)
            )
        matches.sort(key=lambda value: value[0])
        _check_deadline(deadline)
        items = []
        for _, poi_id, rows, fields, distance, reasons, item_warnings in matches[
            : filters.limit
        ]:
            warnings.update(item_warnings)
            items.append(_item(poi_id, rows, fields, distance, reasons, warnings))
        result = LocalPOISearchV1(
            schema_version="local-poi-search/1.0",
            snapshot_id="poi-snapshot-" + uuid4().hex,
            snapshot_at=at,
            items=items,
            warnings=sorted(warnings),
            diagnostics=SearchDiagnosticsV1(
                candidate_count=len(grouped),
                returned_count=len(items),
                query_ms=round((monotonic() - started) * 1000, 3),
            ),
        )
        while (
            len(json_text(result.model_dump(mode="json")).encode("utf-8"))
            > MAX_PAYLOAD_BYTES
        ):
            _check_deadline(deadline)
            if "RESULT_SIZE_LIMITED" not in result.warnings:
                result.warnings.append("RESULT_SIZE_LIMITED")
            result.items.pop()
            result.diagnostics.returned_count = len(result.items)
        _check_deadline(deadline)
        return result
    except sqlite3.Error as exc:
        if monotonic() >= deadline:
            raise SearchFailure(
                "DEADLINE_EXCEEDED",
                "Local search exceeded its time budget.",
                retryable=True,
            ) from exc
        raise SearchFailure(
            "DB_UNAVAILABLE",
            "Local POI search is temporarily unavailable.",
            retryable=True,
        ) from exc
    except (OSError, RuntimeError) as exc:
        raise SearchFailure(
            "DB_UNAVAILABLE",
            "Local POI database is unavailable or requires migration.",
            retryable=True,
        ) from exc
    finally:
        if connection is not None:
            connection.close()
