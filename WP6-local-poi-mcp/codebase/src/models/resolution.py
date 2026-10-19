"""Replaceable resolver boundary; the ingester remains the only writer."""

# Shared interface: Kovan implements matching; Zong Han provides storage access.
# TODO(Kovan + Zong Han): Agree the additional read-only candidate lookups
# needed for cross-provider matching, then update ResolutionView and the
# database ResolverView adapter together.

from typing import Literal, Protocol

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


class ResolutionPlan(ContractModel):
    assignments: list[ObservationDecisionV1]
    new_pois: list[NewPOI] = Field(default_factory=list)


class ResolutionView(Protocol):
    def source_poi(self, provider_id: str, provider_record_id: str) -> str | None: ...
    def poi_domain(self, poi_id: str) -> str | None: ...


class Resolver(Protocol):
    def resolve(
        self, batch: POIObservationBatchV1, view: ResolutionView
    ) -> ResolutionPlan: ...
