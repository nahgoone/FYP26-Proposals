"""Ingestion boundary contracts, independent of the SQLite table definitions.

Validate a JSON string with POIObservationBatchV1.model_validate_json(payload),
or a Python dictionary with .model_validate(payload). Use .model_dump(mode="json")
before serializing nested values into SQLite JSON TEXT columns.

These models implement the supplied v1 examples, not an unseen formal JSON
Schema. Undefined decision/status vocabularies remain non-empty strings.
The contents of links, errors and warnings remain JSON values until their
individual contracts are specified. MCP search contracts are a later step.
"""

from datetime import datetime, timezone
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StringConstraints,
    model_validator,
)


def _parse_timestamp(value: object) -> datetime:
    """Accept ISO datetime strings or datetime objects, never Unix numbers."""
    if isinstance(value, str):
        if "T" not in value:
            raise ValueError("timestamp must be an ISO 8601 datetime with a timezone")
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("timestamp must be an ISO 8601 datetime") from exc
    if isinstance(value, datetime):
        return value
    raise ValueError("timestamp must be an ISO 8601 string or aware datetime")


NonEmptyText = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]
NonNegativeInt = Annotated[int, Field(ge=0)]
Timestamp = Annotated[
    AwareDatetime,
    BeforeValidator(_parse_timestamp),
    AfterValidator(lambda value: value.astimezone(timezone.utc)),
]


class ContractModel(BaseModel):
    """Reject unknown fields, numeric strings, booleans as numbers, and NaN."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Coordinates(ContractModel):
    latitude: Annotated[float, Field(ge=-90, le=90)]
    longitude: Annotated[float, Field(ge=-180, le=180)]


class QueryContext(ContractModel):
    domain: NonEmptyText
    language: NonEmptyText | None = None
    location_text: str | None = None
    center: Coordinates | None = None
    radius_m: Annotated[float, Field(gt=0)] | None = None


class POIObservationV1(ContractModel):
    """One provider record observed in a batch; no canonical poi_id yet."""

    observation_id: NonEmptyText
    rank: Annotated[int, Field(gt=0)] | None = None
    provider_id: NonEmptyText
    tool_name: NonEmptyText
    provider_record_id: NonEmptyText
    observed_at: Timestamp
    name: NonEmptyText
    address: str | None = None
    coordinates: Coordinates | None = None
    categories: list[NonEmptyText] = Field(default_factory=list)
    phone: str | None = None
    url: str | None = None
    rating: float | None = None
    reviews_count: NonNegativeInt | None = None
    # INTEGER matches the ER draft. No undocumented provider-specific scale.
    price_level: int | None = None
    # Preserve the producer's presence list; do not infer it from default values.
    field_presence: list[NonEmptyText] = Field(default_factory=list)
    raw_payload_hash: NonEmptyText
    retention_class: NonEmptyText
    expires_at: Timestamp | None = None
    extensions: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_expiry(self) -> Self:
        if self.expires_at is not None and self.expires_at < self.observed_at:
            raise ValueError("expires_at cannot precede observed_at")
        return self


class POIObservationBatchV1(ContractModel):
    schema_version: Literal["poi-observation-batch/1.0"]
    batch_id: NonEmptyText
    request_id: NonEmptyText
    captured_at: Timestamp
    query_context: QueryContext
    observations: list[POIObservationV1]
    within_batch_links: list[JsonValue] = Field(default_factory=list)
    provider_errors: list[JsonValue] = Field(default_factory=list)
    extensions: dict[str, JsonValue] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_observation_ids(self) -> Self:
        ids = [observation.observation_id for observation in self.observations]
        if len(ids) != len(set(ids)):
            raise ValueError("observation_id must be unique within a batch")
        return self


class IngestCountsV1(ContractModel):
    received: NonNegativeInt
    inserted_observations: NonNegativeInt
    updated_observations: NonNegativeInt
    created_entities: NonNegativeInt
    linked_to_existing: NonNegativeInt
    ambiguous: NonNegativeInt
    rejected: NonNegativeInt


class ObservationDecisionV1(ContractModel):
    """One entry of the receipt's assignments array."""

    observation_id: NonEmptyText
    poi_id: NonEmptyText | None
    decision: NonEmptyText
    # Student A proposal (commit 2): confidence may be None (no score is made;
    # the decision and its audit record explain it). Still required as a key,
    # so a resolver states it explicitly. Original:
    #   confidence: Annotated[float, Field(ge=0, le=1)]
    confidence: Annotated[float, Field(ge=0, le=1)] | None
    merge_audit_id: NonEmptyText | None = None

    # Student A proposal (commit 2): an "ambiguous" decision may point to the
    # unresolved place made for it (ingestion checks the place's status);
    # "rejected" still selects none. See docs/student-a-proposals.md, change 2.
    # Original: both "ambiguous" and "rejected" required poi_id to be None.
    @model_validator(mode="after")
    def check_unresolved_decision(self) -> Self:
        if self.decision == "rejected" and self.poi_id is not None:
            raise ValueError("rejected decisions cannot select a poi_id")
        return self


class POIIngestReceiptV1(ContractModel):
    schema_version: Literal["poi-ingest-receipt/1.0"]
    batch_id: NonEmptyText
    status: NonEmptyText
    # Determined per call by ingestion logic, not stored as a table column.
    idempotent_replay: bool
    counts: IngestCountsV1
    assignments: list[ObservationDecisionV1]
    warnings: list[JsonValue] = Field(default_factory=list)
    errors: list[JsonValue] = Field(default_factory=list)
    committed_at: Timestamp | None

    @model_validator(mode="after")
    def check_receipt(self) -> Self:
        ids = [assignment.observation_id for assignment in self.assignments]
        if len(ids) != len(set(ids)):
            raise ValueError("an observation can have only one assignment per receipt")
        if self.status == "committed" and self.committed_at is None:
            raise ValueError("a committed receipt requires committed_at")
        return self
