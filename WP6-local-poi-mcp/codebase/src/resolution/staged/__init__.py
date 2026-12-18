"""Staged identity matching: Match Guide Part A as one small class per part.

Use it through the shared resolver interface:

    from src.resolution.staged import StagedResolver
    receipt = ingest_batch(batch, db_path, resolver=StagedResolver())

What is on and off is set in policy.MatchPolicy; docs/matching.md maps every
part of Part A to its class.
"""

from src.resolution.staged.ids import RandomIds, RepeatableIds
from src.resolution.staged.policy import DEFAULT_POLICY, MatchPolicy
from src.resolution.staged.resolver import BatchResolution, ResolutionError, StagedResolver

__all__ = ["StagedResolver", "BatchResolution", "ResolutionError", "MatchPolicy", "DEFAULT_POLICY",
           "RandomIds", "RepeatableIds"]
