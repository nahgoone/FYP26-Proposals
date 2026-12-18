"""Boundary checks for supplied JSON and common producer mistakes."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.models.contracts import POIIngestReceiptV1, POIObservationBatchV1


FIXTURE = Path(__file__).resolve().parents[1] / "synthetic-data/fixtures/example_batch.json"


@pytest.fixture
def batch():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def receipt():
    return {
        "schema_version": "poi-ingest-receipt/1.0",
        "batch_id": "01JEXAMPLEBATCH001",
        "status": "committed",
        "idempotent_replay": False,
        "counts": {
            "received": 1, "inserted_observations": 1,
            "updated_observations": 0, "created_entities": 0,
            "linked_to_existing": 1, "ambiguous": 0, "rejected": 0,
        },
        "assignments": [{
            "observation_id": "gmap:place:abc",
            "poi_id": "poi_001", "decision": "exact_provider_id",
            "confidence": 1.0, "merge_audit_id": None,
        }],
        "warnings": [], "errors": [],
        "committed_at": "2026-08-20T10:30:01Z",
    }


def test_example_round_trips_through_python_json_and_schema(batch):
    model = POIObservationBatchV1.model_validate(batch)
    assert model.model_dump(mode="json") == batch
    assert POIObservationBatchV1.model_validate_json(model.model_dump_json()) == model
    schema = POIObservationBatchV1.model_json_schema()
    assert schema["additionalProperties"] is False
    assert "schema_version" in schema["required"]
    assert schema["$defs"]["POIObservationV1"]["properties"]["observed_at"]["format"] == "date-time"


@pytest.mark.parametrize("scope", ["batch", "observation", "context"])
def test_unknown_fields_are_not_silently_dropped(batch, scope):
    target = {"batch": batch, "observation": batch["observations"][0],
              "context": batch["query_context"]}[scope]
    target["misspelled_field"] = True
    with pytest.raises(ValidationError):
        POIObservationBatchV1.model_validate(batch)


@pytest.mark.parametrize("field,value", [
    ("rank", 0), ("rank", True), ("rank", "1"),
    ("reviews_count", -1), ("reviews_count", "120"),
    ("rating", float("nan")), ("rating", float("inf")),
    ("price_level", "$$"), ("name", "  "),
    ("provider_record_id", ""),
    ("observed_at", "2026-08-20T10:29:58"),
    ("observed_at", 1787221798),
    ("expires_at", "2026-08-19T10:29:58Z"),
])
def test_invalid_observation_fields(batch, field, value):
    batch["observations"][0][field] = value
    with pytest.raises(ValidationError):
        POIObservationBatchV1.model_validate(batch)


def test_coordinates_reject_out_of_range_and_incomplete_pairs(batch):
    observation = batch["observations"][0]
    observation["coordinates"]["latitude"] = 91
    with pytest.raises(ValidationError):
        POIObservationBatchV1.model_validate(batch)
    observation["coordinates"] = {"latitude": 1.333}
    with pytest.raises(ValidationError):
        POIObservationBatchV1.model_validate(batch)


def test_timestamps_normalize_to_utc(batch):
    batch["captured_at"] = "2026-08-20T18:30:00+08:00"
    model = POIObservationBatchV1.model_validate(batch)
    assert model.model_dump(mode="json")["captured_at"] == "2026-08-20T10:30:00Z"


def test_duplicate_observation_ids_are_rejected_within_batch(batch):
    batch["observations"].append(deepcopy(batch["observations"][0]))
    with pytest.raises(ValidationError, match="unique within a batch"):
        POIObservationBatchV1.model_validate(batch)


def test_five_distinct_google_results_in_one_batch_are_valid(batch):
    first = batch["observations"][0]
    batch["observations"] = []
    for rank, record in enumerate(["abc", "def", "ghi", "jkl", "mno"], 1):
        observation = deepcopy(first)
        observation.update(observation_id=f"gmap:place:{record}",
                           provider_record_id=record, rank=rank)
        batch["observations"].append(observation)
    assert len(POIObservationBatchV1.model_validate(batch).observations) == 5


def test_empty_provider_error_batch_is_valid(batch):
    batch["observations"] = []
    batch["provider_errors"] = [{"provider_id": "serpapi-google-maps", "code": "TIMEOUT"}]
    assert POIObservationBatchV1.model_validate(batch).observations == []


def test_supplied_extensions_and_presence_are_preserved(batch):
    batch["extensions"] = {"fixture": True, "nested": [1, None, {"x": "y"}]}
    model = POIObservationBatchV1.model_validate(batch)
    assert model.model_dump(mode="json")["extensions"] == batch["extensions"]
    assert model.observations[0].field_presence == batch["observations"][0]["field_presence"]


def test_receipt_round_trip_and_generated_schema(receipt):
    model = POIIngestReceiptV1.model_validate(receipt)
    assert model.model_dump(mode="json") == receipt
    assert POIIngestReceiptV1.model_validate_json(model.model_dump_json()) == model
    assert POIIngestReceiptV1.model_json_schema()["additionalProperties"] is False


@pytest.mark.parametrize("label", ["ambiguous", "rejected"])
def test_unresolved_decision_accepts_null_poi_and_rejects_selected_poi(receipt, label):
    receipt["assignments"][0]["decision"] = label
    receipt["assignments"][0]["poi_id"] = None
    assert POIIngestReceiptV1.model_validate(receipt).assignments[0].poi_id is None
    receipt["assignments"][0]["poi_id"] = "poi_001"
    # Student A proposal (commit 2): an "ambiguous" decision may select the
    # unresolved place made for it (ingestion checks the status); "rejected"
    # still may not. See docs/student-a-proposals.md, change 2.
    # Original: both labels raised ValidationError here.
    if label == "ambiguous":
        assert POIIngestReceiptV1.model_validate(receipt).assignments[0].poi_id == "poi_001"
        return
    with pytest.raises(ValidationError):
        POIIngestReceiptV1.model_validate(receipt)


@pytest.mark.parametrize("change", ["count", "confidence", "commit", "duplicate", "version"])
def test_invalid_receipts(receipt, change):
    if change == "count":
        receipt["counts"]["received"] = -1
    elif change == "confidence":
        receipt["assignments"][0]["confidence"] = 1.1
    elif change == "commit":
        receipt["committed_at"] = None
    elif change == "duplicate":
        receipt["assignments"].append(deepcopy(receipt["assignments"][0]))
    else:
        receipt["schema_version"] = "poi-ingest-receipt/2.0"
    with pytest.raises(ValidationError):
        POIIngestReceiptV1.model_validate(receipt)
