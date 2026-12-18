"""POI identity resolution; matching implementations return plans without writes."""

from src.resolution.resolvers import SourceIdentityResolver, SuppliedPlanResolver
# Student A proposal (commit 2): the staged resolver (Match Guide Part A).
from src.resolution.staged import StagedResolver

__all__ = ["SourceIdentityResolver", "SuppliedPlanResolver", "StagedResolver"]
