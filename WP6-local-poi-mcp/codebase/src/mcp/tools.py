"""Transport-independent search boundary with sanitized, typed errors."""

from datetime import datetime
from pathlib import Path

from src.db.repository import json_text
from src.models.search import SearchLocalPOIsInput, SearchResponse, search_error
from src.retrieval import SearchFailure, search_local_pois

MAX_ARGUMENT_BYTES = 16 * 1024


def execute_search(arguments: dict, db_path: str | Path | None = None,
                   *, now: datetime | None = None) -> SearchResponse:
    try:
        if len(json_text(arguments).encode("utf-8")) > MAX_ARGUMENT_BYTES:
            return search_error("INVALID_FILTER", "Search arguments exceed the size limit.")
        filters = SearchLocalPOIsInput.model_validate(arguments)
    except (ValueError, TypeError, OverflowError):
        return search_error("INVALID_FILTER", "Invalid local search filters.")
    try:
        return search_local_pois(filters, db_path, now=now)
    except SearchFailure as exc:
        return search_error(exc.code, str(exc), retryable=exc.retryable)
    except Exception:
        return search_error("INTERNAL_ERROR", "Local POI search could not be completed.")
