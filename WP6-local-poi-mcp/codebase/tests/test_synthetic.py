"""Verify generated evidence against labels, without importing a matcher."""

import csv
import json
import runpy
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import pytest
from pydantic import ValidationError

from src.models.contracts import POIObservationBatchV1

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "synthetic-data"


@pytest.fixture(scope="module")
def generator():
    # The development script deliberately lives outside the application package.
    return runpy.run_path(str(DATA / "generate_synthetic.py"))


@pytest.fixture
def settings():
    value = json.loads((DATA / "configs/synthetic.json").read_text())
    value.update(entity_count=4, rounds=2)
    return value


def generate(generator, settings):
    config = generator["SyntheticConfig"].model_validate(settings)
    return generator["generate_dataset"](config)


def test_dataset_counts_and_single_provider_batches(generator, settings):
    dataset = generate(generator, settings)
    assert len(dataset.entities) == 4
    assert len(dataset.batches) == 4
    assert len(dataset.expected_assignments) == 16
    assert len(dataset.calls) == 5
    for batch in dataset.batches:
        assert len({row.provider_id for row in batch.observations}) == 1
        assert len(batch.observations) == 4
        assert (
            POIObservationBatchV1.model_validate_json(batch.model_dump_json()) == batch
        )


def test_fixed_seed_produces_identical_files(generator, settings, tmp_path):
    first = generate(generator, settings)
    second = generate(generator, settings)
    left, right = tmp_path / "left", tmp_path / "right"
    generator["write_dataset"](first, left)
    generator["write_dataset"](second, right)
    relative_files = {
        path.relative_to(left) for path in left.rglob("*") if path.is_file()
    }
    assert relative_files == {
        path.relative_to(right) for path in right.rglob("*") if path.is_file()
    }
    for relative in relative_files:
        assert (left / relative).read_bytes() == (right / relative).read_bytes()


def test_changed_seed_changes_dataset_and_namespace(generator, settings):
    first = generate(generator, settings)
    settings["seed"] += 1
    second = generate(generator, settings)
    assert first.dataset_id != second.dataset_id
    assert first.entities != second.entities
    assert first.batches[0].batch_id != second.batches[0].batch_id


def test_provider_identity_is_stable_and_hashes_distinguish_refresh(
    generator, settings
):
    settings["missing_field_probability"] = 0.0
    dataset = generate(generator, settings)
    first, later = dataset.batches[0], dataset.batches[2]
    assert first.batch_id != later.batch_id
    for index, (old, new) in enumerate(zip(first.observations, later.observations)):
        assert (old.provider_id, old.provider_record_id, old.observation_id) == (
            new.provider_id,
            new.provider_record_id,
            new.observation_id,
        )
        assert new.observed_at > old.observed_at
        if index % 2 == 0:
            assert old.raw_payload_hash == new.raw_payload_hash
        else:
            assert old.raw_payload_hash != new.raw_payload_hash
    assert all(len(row.raw_payload_hash) == 71 for row in first.observations)


def test_truth_separates_homonyms_and_links_providers(generator, settings):
    dataset = generate(generator, settings)
    first, second = dataset.entities[:2]
    assert first["name"] == second["name"]
    assert first["expected_entity_id"] != second["expected_entity_id"]
    assert first["coordinates"] != second["coordinates"]
    labels = defaultdict(set)
    for row in dataset.expected_assignments:
        labels[row["expected_entity_id"]].add(row["provider_id"])
    assert len(labels) == settings["entity_count"]
    assert all(len(providers) == 2 for providers in labels.values())
    for batch in dataset.batches:
        assert "truth_" not in batch.model_dump_json()
        for observation in batch.model_dump(mode="json")["observations"]:
            assert "expected_entity_id" not in observation
            assert "poi_id" not in observation
            assert "expected_entity_id" not in observation["extensions"]
            assert observation["phone"] is None
            if observation["provider_id"] == "serpapi-yelp":
                assert observation["url"] is None
                assert "yelp_slug" in observation["extensions"]
        assert batch.extensions["country"] == "SG"
        assert batch.extensions["synthetic"] is True


def test_replay_references_the_exact_original_file(generator, settings):
    dataset = generate(generator, settings)
    assert dataset.calls[-1]["batch_file"] == dataset.calls[0]["batch_file"]
    assert dataset.calls[-1]["batch_id"] == dataset.calls[0]["batch_id"]
    assert dataset.calls[-1]["expected_idempotent_replay"] is True
    assert all(not row["expected_idempotent_replay"] for row in dataset.calls[:-1])
    settings["include_replay"] = False
    without_replay = generate(generator, settings)
    assert len(without_replay.calls) == len(without_replay.batches)


def test_missing_fields_have_normalized_nulls_but_preserve_presence(
    generator, settings
):
    settings["missing_field_probability"] = 1.0
    settings["retention_days"] = 30  # deliberately exercise experimental expiry
    dataset = generate(generator, settings)
    observation = dataset.batches[0].observations[0]
    assert observation.coordinates is None
    assert observation.address is None
    assert observation.categories == []
    assert "coordinates" not in observation.field_presence
    assert "categories" not in observation.field_presence
    assert "name" in observation.field_presence
    assert (observation.expires_at - observation.observed_at).days == settings[
        "retention_days"
    ]


@pytest.mark.parametrize(
    "key,value",
    [
        ("entity_count", 0),
        ("rounds", 0),
        ("entity_count", 1),
        ("seed", True),
        ("radius_m", 0),
        ("retention_days", -1),
        ("missing_field_probability", 1.1),
        ("coordinate_jitter_m", -1),
        ("providers", []),
        ("start_at", "2026-10-19T00:00:00"),
    ],
)
def test_invalid_generation_settings_are_rejected(generator, settings, key, value):
    settings[key] = value
    with pytest.raises(ValidationError):
        generator["SyntheticConfig"].model_validate(settings)


def test_duplicate_provider_ids_are_rejected(generator, settings):
    settings["providers"][1]["provider_id"] = settings["providers"][0]["provider_id"]
    with pytest.raises(ValidationError):
        generator["SyntheticConfig"].model_validate(settings)


def test_exports_and_sequence_reference_the_same_observations(
    generator, settings, tmp_path
):
    dataset = generate(generator, settings)
    output = tmp_path / "dataset"
    generator["write_dataset"](dataset, output)
    with (output / "expected_assignments.csv").open(newline="") as handle:
        expected = list(csv.DictReader(handle))
    with (output / "observations.csv").open(newline="") as handle:
        observations = list(csv.DictReader(handle))
    expected_keys = {(row["batch_id"], row["observation_id"]) for row in expected}
    actual_keys = {(row["batch_id"], row["observation_id"]) for row in observations}
    assert len(expected_keys) == len(expected) == 16
    assert actual_keys == expected_keys
    sequence = json.loads((output / "ingestion_sequence.json").read_text())
    for call in sequence["calls"]:
        batch = POIObservationBatchV1.model_validate_json(
            (output / call["batch_file"]).read_text()
        )
        assert batch.batch_id == call["batch_id"]
    # CSV JSON subfields remain valid JSON rather than Python list representations.
    for row in observations:
        assert isinstance(json.loads(row["categories_json"]), list)
        assert isinstance(json.loads(row["extensions_json"]), dict)


def test_existing_output_is_preserved(generator, settings, tmp_path):
    output = tmp_path / "existing"
    output.mkdir()
    marker = output / "user-file.txt"
    marker.write_text("keep me")
    with pytest.raises(FileExistsError):
        generator["write_dataset"](generate(generator, settings), output)
    assert marker.read_text() == "keep me"
    assert list(output.iterdir()) == [marker]


def test_fixed_fixtures_have_independent_labels_and_valid_replay():
    fixtures = DATA / "fixtures"
    expected = json.loads((fixtures / "expected_fixtures.json").read_text())
    observed_keys = set()
    for call in expected["calls"]:
        batch = POIObservationBatchV1.model_validate_json(
            (fixtures / call["batch_file"]).read_text()
        )
        observed_keys.update(
            (batch.batch_id, row.observation_id) for row in batch.observations
        )
    labels = {
        (row["batch_id"], row["observation_id"]): row["expected_entity_id"]
        for row in expected["assignments"]
    }
    assert set(labels) == observed_keys
    assert len(set(labels.values())) == 3
    assert expected["calls"][0]["batch_file"] == expected["calls"][-1]["batch_file"]
    assert expected["calls"][-1]["expected_idempotent_replay"] is True


def test_cli_runs_from_outside_the_project(tmp_path):
    output = tmp_path / "cli-output"
    result = subprocess.run(
        [sys.executable, str(DATA / "generate_synthetic.py"), "--output", str(output)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert "120 observations in 6 batches" in result.stdout
    summary = json.loads((output / "dataset_summary.json").read_text())
    assert summary["counts"]["ingestion_calls_including_replay"] == 7
