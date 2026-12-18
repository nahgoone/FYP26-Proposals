"""Conservative baseline: exact provider identity only, never fuzzy matching."""

# TODO(Kovan): Implement and evaluate cross-provider POI matching through the Resolver interface, including candidate selection, similarity scoring,
# decision thresholds and ambiguous/rejected outcomes.
# Keep SourceIdentityResolver as the exact-provider-identity baseline.
# Return a ResolutionPlan; ingestion owns database writes and transactions.

from uuid import uuid4

from src.models.contracts import ObservationDecisionV1, POIObservationBatchV1
from src.models.resolution import NewPOI, ResolutionPlan, ResolutionView


class SourceIdentityResolver:
    def resolve(
        self, batch: POIObservationBatchV1, view: ResolutionView
    ) -> ResolutionPlan:
        assignments = []
        new_pois = []
        planned: dict[tuple[str, str], str] = {}
        for observation in batch.observations:
            key = observation.provider_id, observation.provider_record_id
            existing = view.source_poi(*key)
            if existing is not None:
                # Student A proposal (commit 2), WAITING FOR THE SUPERVISOR'S
                # CONFIRMATION: the same listing found by a search of another
                # domain reuses its stored place instead of failing the whole
                # batch. See docs/student-a-proposals.md, change 3.
                # Original:
                #   if view.poi_domain(existing) != batch.query_context.domain:
                #       raise ValueError("Provider identity belongs to a different domain")
                poi_id, decision = existing, "exact_provider_id"
            elif key in planned:
                poi_id, decision = planned[key], "exact_provider_id"
            else:
                poi_id, decision = "poi_" + uuid4().hex, "new_entity"
                planned[key] = poi_id
                new_pois.append(
                    NewPOI(poi_id=poi_id, domain=batch.query_context.domain)
                )
            assignments.append(
                ObservationDecisionV1(
                    observation_id=observation.observation_id,
                    poi_id=poi_id,
                    decision=decision,
                    confidence=1.0,
                )
            )
        return ResolutionPlan(assignments=assignments, new_pois=new_pois)


class SuppliedPlanResolver:
    """Explicit example/integration decisions, separate from matching logic."""

    def __init__(self, plan: ResolutionPlan | dict):
        self.plan = ResolutionPlan.model_validate(
            plan.model_dump(mode="json") if isinstance(plan, ResolutionPlan) else plan
        )

    def resolve(
        self, batch: POIObservationBatchV1, view: ResolutionView
    ) -> ResolutionPlan:
        return self.plan.model_copy(deep=True)
