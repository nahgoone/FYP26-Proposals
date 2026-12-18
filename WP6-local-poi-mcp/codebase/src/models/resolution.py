"""Replaceable resolver boundary; the ingester remains the only writer."""

# Shared interface: Kovan implements matching; Zong Han provides storage access.
# TODO(Kovan + Zong Han): Agree the additional read-only candidate lookups
# needed for cross-provider matching, then update ResolutionView and the
# database ResolverView adapter together.
# Student A proposal (commit 2): MatchingView below lists the lookups the
# staged resolver uses; the database ResolverView implements them. See
# docs/student-a-proposals.md, change 5.

from typing import Any, Literal, Protocol

from pydantic import Field

from src.models.contracts import (
    ContractModel,
    NonEmptyText,
    ObservationDecisionV1,
    POIObservationBatchV1,
)

Domain = Literal["restaurant", "hotel", "attraction"]


class NewPOI(ContractModel):
    poi_id: NonEmptyText
    domain: Domain
    # Student A proposal (commit 2): "unresolved" for a place made for an
    # unsure record, and the place it might duplicate (rule R8). Defaults keep
    # existing plans valid. See docs/student-a-proposals.md, change 2.
    status: Literal["normal", "unresolved"] = "normal"
    possible_duplicate_of: NonEmptyText | None = None


# Student A proposal (commit 2): one audit record per decision (Match Guide
# Part A 11.4). It names no place details: IDs, rule, reason and evidence
# words only. See docs/student-a-proposals.md, change 4.
class MergeAuditRecord(ContractModel):
    merge_audit_id: NonEmptyText
    observation_id: NonEmptyText
    poi_id: NonEmptyText | None
    outcome: NonEmptyText
    rule_id: NonEmptyText
    reason_code: NonEmptyText
    candidate_poi_ids: list[NonEmptyText] = Field(default_factory=list)
    policy_version: NonEmptyText
    decision_json: dict[str, Any]


# Student A proposal (commit 2): the searchable keys of one record, and the
# cleaned copy of its listing, for storage's match index. See
# docs/student-a-proposals.md, change 5.
class MatchIndexEntry(ContractModel):
    observation_id: NonEmptyText
    provider_id: NonEmptyText
    provider_record_id: NonEmptyText
    source_key: list[NonEmptyText]
    poi_id: NonEmptyText
    version: int = Field(gt=0)
    exact_name_key: str | None = None
    token_name_key: str | None = None
    house_number: str | None = None
    street: str | None = None
    country: str | None = None
    postcode: str | None = None
    phone_key: str | None = None
    website_key: str | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    fallback_key: str | None = None
    bundle: dict[str, Any]


class ResolutionPlan(ContractModel):
    assignments: list[ObservationDecisionV1]
    new_pois: list[NewPOI] = Field(default_factory=list)
    # Student A proposal (commit 2): optional, so existing plans stay valid.
    audits: list[MergeAuditRecord] = Field(default_factory=list)
    match_index: list[MatchIndexEntry] = Field(default_factory=list)


class ResolutionView(Protocol):
    def source_poi(self, provider_id: str, provider_record_id: str) -> str | None: ...
    def poi_domain(self, poi_id: str) -> str | None: ...


# Student A proposal (commit 2): the read-only lookups of the staged resolver
# (Match Guide Part A 8.1 and 8.2). A "bundle" is the cleaned copy of one
# listing's newest version, as stored in the match index. The existing
# exact-ID resolver needs only ResolutionView.
class MatchingView(ResolutionView, Protocol):
    def source_owners(self, source_key) -> set: ...
    def source_current(self, source_key) -> dict | None: ...
    def fallback_key_sources(self, fallback_key) -> list: ...
    def bundles_near(self, point, radius_m) -> list: ...
    def bundles_by_name(self, exact_key, token_key) -> list: ...
    def bundles_by_address(self, house_number, street) -> list: ...
    def bundles_by_postcode(self, country, postcode) -> list: ...
    def bundles_by_phone(self, phone_key) -> list: ...
    def bundles_by_website(self, website_key) -> list: ...
    def place_bundles(self, poi_id) -> list: ...
    def place(self, poi_id) -> dict | None: ...
    def places_by_alias(self, exact_key, token_key) -> list: ...
    def alias_hit(self, poi_id, name) -> bool: ...
    def is_verified_different(self, poi_id, provider_id, provider_record_id) -> bool: ...


class Resolver(Protocol):
    def resolve(
        self, batch: POIObservationBatchV1, view: ResolutionView
    ) -> ResolutionPlan: ...
