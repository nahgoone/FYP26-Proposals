"""Local retrieval API, independent of the MCP transport."""

from src.retrieval.search import SearchFailure, search_local_pois

__all__ = ["SearchFailure", "search_local_pois"]
