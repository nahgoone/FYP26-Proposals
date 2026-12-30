"""Checks for unresolved places in the app search (Match Guide Part A 11.6).

The search returns a place we are not sure about from the start, with the sign
status = "unresolved". The sign is read from the place, not from the decision.

Invented records only; no network; temporary databases only (deleted at the end).
Run from the repository root: python student-a-checks/check_local_search.py
"""
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import harness  # noqa: F401  (puts codebase/ on the import path)
from src.db.connection import db_connection, initialize_database
from src.ingestion import ingest_batch
from src.models.search import SearchLocalPOIsInput, output_schema
from src.resolution.staged import RepeatableIds, StagedResolver
from src.retrieval.search import search_local_pois

NOW = datetime(2026, 12, 31, tzinfo=timezone.utc)
G, Y = "serpapi-google-maps", "serpapi-yelp"
ADDRESS = "2 Orchard Turn, Singapore 238801"
ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


def batch(bid, provider, rid, name, address, day):
    return {"schema_version": "poi-observation-batch/1.0", "batch_id": bid, "request_id": "request-" + bid,
            "captured_at": "2026-12-30T00:00:00Z",
            "query_context": {"domain": "restaurant", "language": "en", "location_text": "Example Town"},
            "observations": [{
                "observation_id": "o1", "rank": 1, "provider_id": provider, "provider_record_id": rid,
                "tool_name": "example.search", "observed_at": f"2026-12-{day:02d}T00:00:00Z", "name": name,
                "address": address, "coordinates": {"latitude": 1.304, "longitude": 103.832}, "categories": [],
                "phone": None, "url": None, "raw_payload_hash": "sha256:example",
                "field_presence": ["name", "address", "coordinates"], "retention_class": "project-use"}],
            "provider_errors": [], "extensions": {"country": "SG"}}


with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "search.db"
    with db_connection(path) as connection:
        initialize_database(connection)
    resolver = StagedResolver(ids=RepeatableIds(prefix="poi_"))

    def save(*args):
        return ingest_batch(batch(*args), path, resolver=resolver, now=NOW).assignments[0].decision

    def find(**filters):
        request = SearchLocalPOIsInput(**{"query": "example", "domain": "restaurant", **filters})
        return search_local_pois(request, path, now=NOW)

    def signs(**filters):
        return {i.poi_id: i.status for i in find(**filters).items}

    BOTH = {"poi_0001": "normal", "poi_0002": "unresolved"}
    save("b1", G, "g1", "Example Cafe", ADDRESS.replace("Turn,", "Turn #02-15,"), 10)
    check("a Yelp record without a unit: not sure", save("b2", Y, "y1", "Example Cafe", ADDRESS, 11), "ambiguous")
    check("BT10 both places are returned at once, each with its sign", signs(), BOTH)
    item = next(i for i in find().items if i.status == "unresolved")
    check("the unresolved place shows its own record", (item.name, item.address, item.source_names),
          ("Example Cafe", ADDRESS, [Y]))
    check("the same Yelp record comes back", save("b3", Y, "y1", "Example Cafe", ADDRESS, 12), "exact_provider_id")
    check("BT10 still both, with the same signs", signs(), BOTH)
    check("filters work on unresolved places too", (signs(sources=[Y]), signs(sources=[G])),
          ({"poi_0002": "unresolved"}, {"poi_0001": "normal"}))

    schema = str(output_schema())
    check("the MCP output schema has the field", "'status'" in schema and "'unresolved'" in schema, True)
    from src.mcp.server import _tool_result
    sent = _tool_result(find())
    check("the MCP server passes the sign on", (sent.isError, {i["poi_id"]: i["status"] for i in sent.structuredContent["items"]}),
          (False, BOTH))

    with db_connection(path) as connection:
        connection.execute("BEGIN")
        connection.execute("UPDATE pois SET status='normal', possible_duplicate_of=NULL WHERE poi_id='poi_0002'")
    check("BT19 the sign follows the place, not the old decision", signs(), {**BOTH, "poi_0002": "normal"})
    with db_connection(path) as connection:
        connection.execute("BEGIN")
        connection.execute("UPDATE observation_decisions SET decision='rejected', poi_id=NULL, merge_audit_id=NULL "
                           "WHERE batch_id='b1'")
    check("a rejected record is still left out", signs(), {"poi_0002": "normal"})

print(f"Local search checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
