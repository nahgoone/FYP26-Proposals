"""Generate reproducible ingestion batches and independent evaluation labels.

Run from codebase: uv run python synthetic-data/generate_synthetic.py
This development script imports WP6 contracts but never connects to SQLite.
"""

import argparse
import csv
import hashlib
import json
import math
import random
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Self

from pydantic import Field, model_validator

from src.models.contracts import (
    ContractModel, Coordinates, NonEmptyText, POIObservationBatchV1, Timestamp,
)


DATA_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = DATA_DIR / "configs" / "synthetic.json"
DEFAULT_OUTPUT = DATA_DIR / "generated" / "synthetic"
GENERATOR_VERSION = "synthetic/1"


class ProviderConfig(ContractModel):
    provider_id: NonEmptyText
    tool_name: NonEmptyText
    observation_prefix: NonEmptyText


class SyntheticConfig(ContractModel):
    """Development settings, separate from application boundary contracts."""

    seed: int
    entity_count: Annotated[int, Field(gt=0)]
    rounds: Annotated[int, Field(gt=0)]
    start_at: Timestamp
    round_interval_hours: Annotated[int, Field(gt=0)]
    retention_days: Annotated[int, Field(gt=0)]
    domain: NonEmptyText
    language: NonEmptyText
    location_text: NonEmptyText
    center: Coordinates
    radius_m: Annotated[float, Field(gt=0)]
    coordinate_jitter_m: Annotated[float, Field(ge=0)]
    missing_field_probability: Annotated[float, Field(ge=0, le=1)]
    include_same_name_entities: bool
    include_replay: bool
    providers: Annotated[list[ProviderConfig], Field(min_length=1)]

    @model_validator(mode="after")
    def check_settings(self) -> Self:
        if self.include_same_name_entities and self.entity_count < 2:
            raise ValueError("same-name examples require at least two entities")
        for attribute in ("provider_id", "observation_prefix"):
            values = [getattr(provider, attribute) for provider in self.providers]
            if len(values) != len(set(values)):
                raise ValueError(f"providers must have unique {attribute} values")
        return self


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _digest(value: object) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _offset(center: Coordinates, distance_m: float, bearing: float) -> dict:
    """Move a point on a spherical Earth; no provider or geocoding calls."""
    latitude = math.radians(center.latitude)
    longitude = math.radians(center.longitude)
    angle = distance_m / 6_371_000
    moved_lat = math.asin(
        math.sin(latitude) * math.cos(angle)
        + math.cos(latitude) * math.sin(angle) * math.cos(bearing)
    )
    moved_lng = longitude + math.atan2(
        math.sin(bearing) * math.sin(angle) * math.cos(latitude),
        math.cos(angle) - math.sin(latitude) * math.sin(moved_lat),
    )
    return {
        "latitude": round(math.degrees(moved_lat), 7),
        "longitude": round((math.degrees(moved_lng) + 180) % 360 - 180, 7),
    }


def _entities(config: SyntheticConfig, rng: random.Random, dataset_id: str) -> list[dict]:
    entities = []
    for index in range(config.entity_count):
        coordinates = _offset(config.center, rng.random() ** 0.5 * config.radius_m,
                              rng.uniform(0, math.tau))
        name = f"Synthetic {rng.choice(['Garden', 'Harbour', 'Corner', 'Orchid'])} Cafe {index + 1:04d}"
        if config.include_same_name_entities and index < 2:
            name = "Synthetic Common Ground Cafe"
            # Two separate branches share a name but have different locations.
            coordinates = _offset(config.center, config.radius_m / 4,
                                  0 if index == 0 else math.pi)
        entities.append({
            "expected_entity_id": f"truth_{dataset_id}_{index + 1:04d}",
            "domain": config.domain,
            "name": name,
            "address": f"{index + 1} Synthetic Avenue, Singapore",
            "coordinates": coordinates,
            "categories": ["cafe"],
        })
    return entities


def _source_payload(entity: dict, provider: ProviderConfig, provider_index: int,
                    record_id: str, config: SyntheticConfig, rng: random.Random) -> dict:
    name = entity["name"] if provider_index == 0 else entity["name"].upper()
    address = entity["address"]
    if provider_index != 0:
        address = address.replace("Avenue", "Ave")
    payload = {
        "name": name,
        "address": address,
        "coordinates": _offset(Coordinates.model_validate(entity["coordinates"]),
                               rng.uniform(0, config.coordinate_jitter_m),
                               rng.uniform(0, math.tau)),
        "categories": list(entity["categories"]),
        "phone": None,
        "url": f"https://example.invalid/{provider.observation_prefix.replace(':', '/')}/{record_id}",
        "rating": round(rng.uniform(3, 5), 1),
        "reviews_count": rng.randint(0, 500),
        # The valid non-null scale is not yet agreed in the WP6 contract.
        "price_level": None,
    }
    for field in ("address", "coordinates", "categories", "url", "rating", "reviews_count"):
        if rng.random() < config.missing_field_probability:
            payload.pop(field)
    return payload


@dataclass
class SyntheticDataset:
    dataset_id: str
    config: dict
    entities: list[dict]
    batches: list[POIObservationBatchV1]
    expected_assignments: list[dict]
    calls: list[dict]


def generate_dataset(config: SyntheticConfig) -> SyntheticDataset:
    """Create truth labels first, then produce provider views of those entities."""
    settings = config.model_dump(mode="json")
    dataset_id = "syn_" + _digest({"generator": GENERATOR_VERSION, "config": settings})[:12]
    rng = random.Random(config.seed)
    entities = _entities(config, rng, dataset_id)
    record_ids = [
        ["src_" + _digest({"dataset": dataset_id, "provider": provider.provider_id,
                          "index": index})[:24]
         for index in range(config.entity_count)]
        for provider in config.providers
    ]
    # Source payloads stay stable across rounds unless explicitly refreshed below.
    sources = [
        [_source_payload(entity, provider, index, record_ids[index][entity_index], config, rng)
         for entity_index, entity in enumerate(entities)]
        for index, provider in enumerate(config.providers)
    ]
    batches, expected_assignments, calls = [], [], []
    for round_index in range(config.rounds):
        for provider_index, provider in enumerate(config.providers):
            batch_id = f"{dataset_id}_r{round_index + 1:03d}_p{provider_index + 1:02d}"
            captured_at = config.start_at + timedelta(
                hours=config.round_interval_hours * round_index,
                minutes=provider_index,
            )
            observed_at = captured_at - timedelta(seconds=2)
            observations = []
            for index, entity in enumerate(entities):
                record_id = record_ids[provider_index][index]
                observation_id = f"{provider.observation_prefix}:{record_id}"
                payload = deepcopy(sources[provider_index][index])
                if round_index > 0 and index % 2 == 1:
                    # Alternate sources change; the others retain identical hashes.
                    if "reviews_count" in payload:
                        payload["reviews_count"] += 3 * round_index
                    else:
                        payload["name"] += f" (updated {round_index})"
                observations.append({
                    **payload,
                    "observation_id": observation_id,
                    "rank": index + 1,
                    "provider_id": provider.provider_id,
                    "tool_name": provider.tool_name,
                    "provider_record_id": record_id,
                    "observed_at": observed_at,
                    "field_presence": sorted(payload),
                    "raw_payload_hash": "sha256:" + _digest({
                        "provider_id": provider.provider_id,
                        "provider_record_id": record_id,
                        "payload": payload,
                    }),
                    "retention_class": f"derived-fields-{config.retention_days}d",
                    "expires_at": observed_at + timedelta(days=config.retention_days),
                    "extensions": {},
                })
                expected_assignments.append({
                    "batch_id": batch_id,
                    "observation_id": observation_id,
                    "provider_id": provider.provider_id,
                    "provider_record_id": record_id,
                    "expected_entity_id": entity["expected_entity_id"],
                })
            batch = POIObservationBatchV1.model_validate({
                "schema_version": "poi-observation-batch/1.0",
                "batch_id": batch_id,
                "request_id": f"{dataset_id}_request_{len(batches) + 1:04d}",
                "captured_at": captured_at,
                "query_context": {
                    "domain": config.domain, "language": config.language,
                    "location_text": config.location_text,
                    "center": config.center.model_dump(), "radius_m": config.radius_m,
                },
                "observations": observations,
                "within_batch_links": [], "provider_errors": [], "extensions": {},
            })
            batches.append(batch)
            calls.append({
                "call_index": len(calls) + 1,
                "batch_file": f"batches/{batch_id}.json",
                "batch_id": batch_id,
                "expected_idempotent_replay": False,
            })
    if config.include_replay:
        calls.append({**calls[0], "call_index": len(calls) + 1,
                      "expected_idempotent_replay": True})
    return SyntheticDataset(dataset_id, settings, entities, batches, expected_assignments, calls)


def _write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_dataset(dataset: SyntheticDataset, output: Path) -> dict:
    """Write to a NEW directory. Never overwrite a previous dataset or user file."""
    output.mkdir(parents=True, exist_ok=False)
    (output / "batches").mkdir()
    observation_rows = []
    for batch in dataset.batches:
        payload = batch.model_dump(mode="json")
        _write_json(output / "batches" / f"{batch.batch_id}.json", payload)
        for observation in payload["observations"]:
            row = {"batch_id": batch.batch_id, **observation}
            coordinates = row.pop("coordinates")
            row["latitude"] = coordinates["latitude"] if coordinates else None
            row["longitude"] = coordinates["longitude"] if coordinates else None
            for field in ("categories", "field_presence", "extensions"):
                row[f"{field}_json"] = _json(row.pop(field))
            observation_rows.append(row)
    entity_rows = []
    for entity in dataset.entities:
        entity_rows.append({
            "expected_entity_id": entity["expected_entity_id"],
            "domain": entity["domain"], "name": entity["name"],
            "address": entity["address"], **entity["coordinates"],
            "categories_json": _json(entity["categories"]),
        })
    _write_csv(output / "observations.csv", observation_rows)
    _write_csv(output / "expected_entities.csv", entity_rows)
    _write_csv(output / "expected_assignments.csv", dataset.expected_assignments)
    _write_json(output / "ingestion_sequence.json", {"calls": dataset.calls})
    summary = {
        "generator_version": GENERATOR_VERSION,
        "dataset_id": dataset.dataset_id,
        "config": dataset.config,
        "counts": {
            "entities": len(dataset.entities),
            "provider_records": len(dataset.entities) * len(dataset.config["providers"]),
            "unique_batches": len(dataset.batches),
            "observations": len(observation_rows),
            "ingestion_calls_including_replay": len(dataset.calls),
        },
    }
    _write_json(output / "dataset_summary.json", summary)
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT,
                        help="New output directory; existing directories are never overwritten.")
    args = parser.parse_args(argv)
    try:
        config = SyntheticConfig.model_validate_json(args.config.read_text(encoding="utf-8"))
        dataset = generate_dataset(config)
        summary = write_dataset(dataset, args.output)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Generation failed: {exc}\nUse --output to choose a new directory if output already exists.\n")
    print(f"Generated {summary['counts']['observations']} observations in "
          f"{summary['counts']['unique_batches']} batches.")
    print(f"Output: {args.output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
