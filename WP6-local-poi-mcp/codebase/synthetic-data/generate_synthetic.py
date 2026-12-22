"""Generate reproducible, fictional Singapore POI datasets for WP6.

Simulated provider-shaped records are mapped by the current WP6 producer.
The independent entity truth is never passed to the producer or resolver.
Run from codebase: uv run python synthetic-data/generate_synthetic.py
No online calls or SQLite writes are performed by this development script.
"""

import argparse
import csv
import hashlib
import json
import math
import random
import re
import sys
from copy import deepcopy
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.models.contracts import (
    ContractModel,
    Coordinates,
    NonEmptyText,
    POIObservationBatchV1,
    Timestamp,
)
from src.producer.builder import BatchBuilder
from src.producer.mappers import MAPPERS
from src.producer.settings import ProducerSettings

DATA_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = DATA_DIR / "configs" / "synthetic.json"
DEFAULT_OUTPUT = DATA_DIR / "generated" / "synthetic"
GENERATOR_VERSION = "synthetic/2"

Domain = Literal["restaurant", "hotel", "attraction"]
Scenario = Literal[
    "clean",
    "missing_unit",
    "missing_location",
    "address_conflict",
    "location_conflict",
    "name_variation",
]
TOOLS_FOR_DOMAIN = {
    "restaurant": {"gmap.search", "yelp.search"},
    "hotel": {"gmap.hotel.search", "osm.hotel.discover"},
    "attraction": {"gmap.attraction.search", "osm.attraction.discover"},
}
CHALLENGES = (
    "missing_unit",
    "missing_location",
    "address_conflict",
    "location_conflict",
    "name_variation",
)


class ProviderConfig(ContractModel):
    provider_id: NonEmptyText
    tool_name: NonEmptyText
    observation_prefix: NonEmptyText


class ScenarioOverride(ContractModel):
    entity: Annotated[int, Field(gt=0)]  # one-based truth entity number
    provider_id: NonEmptyText
    scenario: Scenario


class SyntheticConfig(ContractModel):
    seed: int
    entity_count: Annotated[int, Field(gt=0, le=10000)]
    rounds: Annotated[int, Field(gt=0, le=100)]
    start_at: Timestamp
    round_interval_hours: Annotated[int, Field(gt=0)]
    # Optional experimental expiry for project-use records; None matches
    # the producer's default. Permanent OSM rows always have no time expiry.
    retention_days: Annotated[int, Field(gt=0, le=3650)] | None = None
    domain: Domain
    language: NonEmptyText
    location_text: NonEmptyText
    center: Coordinates
    radius_m: Annotated[float, Field(gt=0, le=50000)]
    postcode_prefix: Annotated[str, Field(pattern=r"^[0-9]{2}$")] = "60"
    coordinate_jitter_m: Annotated[float, Field(ge=0, le=1000)]
    missing_field_probability: Annotated[float, Field(ge=0, le=1)]
    challenge_probability: Annotated[float, Field(ge=0, le=1)] = 0.15
    scenario_overrides: list[ScenarioOverride] = Field(default_factory=list)
    # Bound each normalized batch well below WP6's 1000-observation limit.
    batch_size: Annotated[int, Field(gt=0, le=250)] = 100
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
        for provider in self.providers:
            if (
                provider.tool_name not in TOOLS_FOR_DOMAIN[self.domain]
                or MAPPERS[provider.tool_name].provider_id != provider.provider_id
            ):
                raise ValueError(
                    f"Unsupported provider/tool for {self.domain}: {provider.tool_name}"
                )
        # Prefixes and all generated identifiers must fit the ingest contract.
        if any(len(p.observation_prefix) > 80 for p in self.providers):
            raise ValueError("observation_prefix must be at most 80 characters")
        keys = [(row.provider_id, row.entity) for row in self.scenario_overrides]
        if len(keys) != len(set(keys)):
            raise ValueError("scenario_overrides must not repeat provider/entity pairs")
        if any(
            row.entity > self.entity_count
            or row.provider_id not in {p.provider_id for p in self.providers}
            for row in self.scenario_overrides
        ):
            raise ValueError(
                "scenario override refers to an unknown provider or entity"
            )
        return self


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _digest(value: object) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _offset(center: Coordinates, distance_m: float, bearing: float) -> dict:
    """Move a point on a spherical Earth; no geocoder or real place lookup."""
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


# Names and street/postcode combinations are invented, not verified businesses.
# A curated first group keeps small demonstrations readable. Larger datasets
# extend these with plausible combinations, with no visible serial numbers.
NAME_BANK = {
    "restaurant": [
        ("Tembusu Kopi & Toast", "cafe"),
        ("Juniper Table", "restaurant"),
        ("Cedar Claypot Kitchen", "restaurant"),
        ("Saffron Trail Kitchen", "restaurant"),
        ("Nanyang Hearth Cafe", "cafe"),
        ("Pandan Leaf Bistro", "restaurant"),
        ("Golden Kettle Kopitiam", "cafe"),
        ("Meranti Noodle House", "restaurant"),
        ("Lime & Chilli Kitchen", "restaurant"),
        ("Blue Tiffin Corner", "restaurant"),
        ("Orchid Steam House", "restaurant"),
        ("Little Lantern Bakery", "cafe"),
    ],
    "hotel": [
        ("Tembusu Quay Hotel", "hotel"),
        ("Meranti House Hotel", "hotel"),
        ("Cedar Bay Lodge", "guest_house"),
        ("Juniper Court Suites", "apartment"),
        ("Orchid Lantern Inn", "hotel"),
        ("Banyan Deck Hostel", "hostel"),
        ("Harbour Finch Resort", "resort"),
        ("Willow Port Hotel", "hotel"),
    ],
    "attraction": [
        ("Tembusu Heritage Gallery", "gallery"),
        ("Meranti Courtyard Garden", "garden"),
        ("Cedar Maritime Museum", "museum"),
        ("Juniper Lantern Park", "park"),
        ("Banyan Ridge Lookout", "viewpoint"),
        ("Orchid Tide Aquarium", "aquarium"),
        ("Willow Grove Art Walk", "artwork"),
        ("Harbour Finch Heritage Centre", "museum"),
    ],
}
BRANDS = (
    "Tembusu",
    "Meranti",
    "Banyan",
    "Pandan",
    "Juniper",
    "Cedar",
    "Orchid",
    "Willow",
    "Saffron",
    "Amber",
    "Jade",
    "Copper",
    "Pearl",
    "Coral",
    "Silver",
    "Golden",
    "Indigo",
    "Cinnamon",
    "Ginger",
    "Citron",
    "Tamarind",
    "Lotus",
    "Hibiscus",
    "Magnolia",
    "Mint",
    "Teak",
    "Grove",
    "River",
    "Harbour",
    "Seaside",
    "Moonlit",
    "Sunlit",
    "Rainleaf",
    "Morning",
    "Blue",
    "Green",
)
MIDDLES = (
    "Lantern",
    "Kettle",
    "Finch",
    "Terrace",
    "Porch",
    "Courtyard",
    "Meadow",
    "Quay",
    "Hearth",
    "Tiffin",
    "Leaf",
    "Trail",
    "Corner",
    "Lane",
    "Grove",
    "Bay",
    "Deck",
    "Bridge",
    "Cove",
    "Market",
    "Garden",
    "House",
    "Breeze",
    "Ridge",
    "Square",
    "Harbour",
    "Pavilion",
    "Nest",
    "Spring",
    "Hill",
    "Vale",
)
SUFFIXES = {
    "restaurant": (
        ("Cafe", "cafe"),
        ("Kopi House", "cafe"),
        ("Bistro", "restaurant"),
        ("Kitchen", "restaurant"),
        ("Noodle Bar", "restaurant"),
        ("Claypot House", "restaurant"),
        ("Tea Room", "cafe"),
    ),
    "hotel": (
        ("Hotel", "hotel"),
        ("Suites", "apartment"),
        ("Lodge", "guest_house"),
        ("Hostel", "hostel"),
        ("Resort", "resort"),
        ("Inn", "hotel"),
    ),
    "attraction": (
        ("Gallery", "gallery"),
        ("Garden", "garden"),
        ("Museum", "museum"),
        ("Park", "park"),
        ("Lookout", "viewpoint"),
        ("Aquarium", "aquarium"),
        ("Art Walk", "artwork"),
    ),
}
STREETS = (
    "Tembusu Vale Road",
    "Meranti Quay Street",
    "Juniper Rise Avenue",
    "Banyan Lantern Road",
    "Cedar Finch Street",
    "Pandan Grove Avenue",
    "Orchid Deck Road",
    "Willow Tiffin Street",
    "Harbour Amber Boulevard",
    "Copperleaf Road",
    "Jade Courtyard Street",
    "Finch Meadow Avenue",
)
GOOGLE_CATEGORY = {
    "cafe": "Cafe",
    "restaurant": "Restaurant",
    "hotel": "Hotel",
    "guest_house": "Guest house",
    "apartment": "Extended stay hotel",
    "hostel": "Hostel",
    "resort": "Resort hotel",
    "gallery": "Art gallery",
    "garden": "Garden",
    "museum": "Museum",
    "park": "Park",
    "viewpoint": "Scenic spot",
    "aquarium": "Aquarium",
    "artwork": "Tourist attraction",
}


def _address(
    entity: dict,
    *,
    unit: bool = True,
    postcode: bool = True,
    abbreviated: bool = False,
    wrong_house: bool = False,
) -> str:
    street = entity["street"]
    if abbreviated:
        street = re.sub(
            r"\b(Road|Street|Avenue|Boulevard)\b",
            lambda m: {
                "Road": "Rd",
                "Street": "St",
                "Avenue": "Ave",
                "Boulevard": "Blvd",
            }[m.group()],
            street,
        )
    parts = [f"{entity['house_number'] + (100 if wrong_house else 0)} {street}"]
    if unit and entity["unit"]:
        parts.append(entity["unit"])
    parts.append("Singapore" + (f" {entity['postcode']}" if postcode else ""))
    return ", ".join(parts)


def _entities(
    config: SyntheticConfig, rng: random.Random, dataset_id: str
) -> list[dict]:
    names = list(NAME_BANK[config.domain])
    # Deterministic selection without making the same brand artificially unique
    # by adding serial numbers. Larger stress tests may naturally contain homonyms.
    extras = [
        (f"{a} {b} {suffix}", subtype)
        for a in BRANDS
        for b in MIDDLES
        for suffix, subtype in SUFFIXES[config.domain]
        if a != b
    ]
    rng.shuffle(extras)
    names.extend(extras)
    entities = []
    for index in range(config.entity_count):
        name, subtype = names[index % len(names)]
        coordinates = _offset(
            config.center,
            rng.random() ** 0.5 * config.radius_m,
            rng.uniform(0, math.tau),
        )
        branch = config.include_same_name_entities and index < 2
        if branch:
            name, subtype = names[0]
            # Widely separated branches, not two provider views of one entity.
            coordinates = _offset(
                config.center, config.radius_m * 0.8, 0 if index == 0 else math.pi
            )
        # Realistic unit notation; hotels/parks generally have no unit.
        unit = (
            f"#{2 + index % 4:02d}-{10 + index % 20:02d}"
            if config.domain == "restaurant" and index % 3 == 2
            else None
        )
        entity = {
            "expected_entity_id": f"truth_{dataset_id}_{index + 1:05d}",
            "entity_number": index + 1,
            "entity_scenario": "same_name_branch" if branch else "ordinary",
            "domain": config.domain,
            "name": name,
            "subtype": subtype,
            "house_number": 10 + index // len(STREETS),
            "street": STREETS[index % len(STREETS)],
            "unit": unit,
            "postcode": f"{config.postcode_prefix}{index:04d}",
            "coordinates": coordinates,
            "categories": [GOOGLE_CATEGORY[subtype]],
        }
        entity["address"] = _address(entity)
        entities.append(entity)
    return entities


def _scenario(
    config: SyntheticConfig,
    provider: ProviderConfig,
    provider_index: int,
    entity: dict,
    rng: random.Random,
    overrides: dict,
) -> str:
    key = (provider.provider_id, entity["entity_number"])
    if key in overrides:
        scenario = overrides[key]
        if scenario == "missing_unit" and not entity["unit"]:
            raise ValueError(
                "missing_unit override requires a truth entity with a unit"
            )
        return scenario
    if provider_index == 0 or rng.random() >= config.challenge_probability:
        return "clean"
    choices = [s for s in CHALLENGES if s != "missing_unit" or entity["unit"]]
    return rng.choice(choices)


def _source_item(
    entity: dict,
    provider: ProviderConfig,
    provider_index: int,
    record_token: str,
    config: SyntheticConfig,
    rng: random.Random,
    scenario: str,
) -> dict:
    """Create one simulated raw tool result, following the actual tool shapes."""
    name = entity["name"]
    if provider_index and rng.random() < 0.3:
        name = name.upper()
    if scenario == "name_variation":
        # A noticeable name variant, not an assumed valid alias.
        name = name.replace(" & ", " and ") if " & " in name else name + " Express"
    osm = provider.provider_id == "openstreetmap"
    address = _address(
        entity,
        unit=not osm and scenario != "missing_unit",
        postcode=not osm,
        abbreviated=provider_index != 0,
        wrong_house=scenario == "address_conflict",
    )
    center = Coordinates.model_validate(entity["coordinates"])
    if scenario == "location_conflict":
        center = Coordinates.model_validate(
            _offset(center, 3000 + rng.uniform(0, 400), rng.uniform(0, math.tau))
        )
    point = _offset(
        center, rng.uniform(0, config.coordinate_jitter_m), rng.uniform(0, math.tau)
    )
    slug = re.sub(r"[^a-z0-9]+", "-", entity["name"].casefold()).strip("-")
    fake_website = f"https://example.invalid/{slug}-{entity['postcode']}"
    item = {"title": name, "address": address, "gps_coordinates": point}
    subtype = entity["subtype"]
    if provider.provider_id == "serpapi-google-maps":
        item.update(
            place_id="sim-g-" + record_token,
            type=GOOGLE_CATEGORY[subtype],
            website=fake_website,
            rating=round(rng.uniform(3.2, 5), 1),
            reviews=rng.randint(8, 680),
        )
        if config.domain == "restaurant":
            item["price"] = rng.choice(["$", "$$", "$$$"])
    elif provider.provider_id == "serpapi-yelp":
        # The mapper expects one encoded-ID item and one slug from the listing
        # link. The .invalid domain is deliberately not a real provider URL.
        listing_slug = slug + "-" + record_token[:10]
        item.update(
            place_ids=["sim-y-" + record_token, listing_slug],
            link="https://example.invalid/biz/" + listing_slug,
            categories=[
                {
                    "title": "Cafes" if subtype == "cafe" else "Restaurants",
                    "link": "https://example.invalid/categories/food",
                }
            ],
            rating=round(rng.uniform(3, 5) * 2) / 2,
            reviews=rng.randint(3, 240),
            price=rng.choice(["$", "$$", "$$$"]),
        )
        # Yelp has no business website in the mapped output. Address and
        # coordinates remain optional (the newer adapter can supply them).
    else:
        # Simulated OSM native IDs are numeric; the non-live link is used only
        # for the real mapper to parse node/way identity.
        item.update(
            link=f"https://example.invalid/way/{int(record_token[:14], 16)}",
            website=fake_website,
        )
        if config.domain == "hotel":
            item["tourism"] = subtype
            if subtype in {"hotel", "resort"}:
                item["stars"] = str(rng.choice([3, 4, 5]))  # class, not rating
        else:
            tag = "leisure" if subtype in {"park", "garden"} else "tourism"
            item.update(
                osm_tag=tag, osm_category=subtype, opening_hours="Mo-Su 09:00-18:00"
            )
        # OSM results have center coordinates, but may lack structured address,
        # website and categories. No review count or consumer rating is invented.
    if scenario == "missing_location":
        item.pop("address", None)
        if not osm:
            item.pop("gps_coordinates", None)
    optional = [
        "address",
        "website",
        "rating",
        "reviews",
        "type",
        "categories",
        "tourism",
        "osm_tag",
        "opening_hours",
        "stars",
        "price",
    ]
    if not osm:
        optional.append("gps_coordinates")
    for field in optional:
        if field in item and rng.random() < config.missing_field_probability:
            item.pop(field)
            if field == "osm_tag":
                item.pop("osm_category", None)
    # No actual or invented dialable phone number; missing stays missing.
    return item


def _refresh(item: dict, provider: ProviderConfig, round_index: int) -> dict:
    result = deepcopy(item)
    if round_index:
        if provider.provider_id == "openstreetmap":
            result["opening_hours"] = (
                "Mo-Su 09:00-19:00" if round_index % 2 else "Mo-Su 09:00-20:00"
            )
        else:
            result["reviews"] = result.get("reviews", 0) + round_index * 3
    return result


@dataclass
class SyntheticDataset:
    dataset_id: str
    config: dict
    entities: list[dict]
    batches: list[POIObservationBatchV1]
    expected_assignments: list[dict]
    calls: list[dict]


def generate_dataset(config: SyntheticConfig) -> SyntheticDataset:
    """Create truth first, then raw tool-shaped views, then real producer output."""
    settings = config.model_dump(mode="json")
    dataset_id = (
        "syn_" + _digest({"generator": GENERATOR_VERSION, "config": settings})[:12]
    )
    rng = random.Random(config.seed)
    entities = _entities(config, rng, dataset_id)
    overrides = {
        (r.provider_id, r.entity): r.scenario for r in config.scenario_overrides
    }
    builder = BatchBuilder(ProducerSettings(country="SG", language=config.language))
    sources = []
    for provider_index, provider in enumerate(config.providers):
        views = []
        for index, entity in enumerate(entities):
            token = _digest(
                {
                    "dataset": dataset_id,
                    "provider": provider.provider_id,
                    "index": index,
                }
            )[:24]
            scenario = _scenario(
                config, provider, provider_index, entity, rng, overrides
            )
            views.append(
                (
                    _source_item(
                        entity, provider, provider_index, token, config, rng, scenario
                    ),
                    scenario,
                )
            )
        sources.append(views)

    batches, expected_assignments, calls = [], [], []
    for round_index in range(config.rounds):
        for provider_index, provider in enumerate(config.providers):
            # One provider per batch is deliberate: it exercises cross-batch identity.
            captured_at = config.start_at + timedelta(
                hours=config.round_interval_hours * round_index,
                minutes=provider_index,
            )
            observed_at = captured_at - timedelta(seconds=2)
            for start in range(0, config.entity_count, config.batch_size):
                end = min(start + config.batch_size, config.entity_count)
                batch_id = (
                    f"{dataset_id}_r{round_index + 1:03d}_p{provider_index + 1:02d}"
                    f"_c{start // config.batch_size + 1:03d}"
                )
                observations = []
                for index in range(start, end):
                    entity = entities[index]
                    original, scenario = sources[provider_index][index]
                    item = _refresh(
                        original, provider, round_index if index % 2 == 1 else 0
                    )
                    observation, reason = builder.observation(
                        provider.tool_name, index - start + 1, item, observed_at
                    )
                    if observation is None:
                        raise RuntimeError(
                            f"Simulated {provider.tool_name} item was rejected: {reason}"
                        )
                    # Preserve a stable observation ID across rounds of the same
                    # provider listing. The DB key is (batch_id, observation_id).
                    record_id = observation["provider_record_id"]
                    observation["observation_id"] = (
                        f"{provider.observation_prefix}:{record_id}"
                    )
                    if (
                        observation["retention_class"] == "project-use"
                        and config.retention_days is not None
                    ):
                        observation["expires_at"] = observed_at + timedelta(
                            days=config.retention_days
                        )
                    observations.append(observation)
                    expected_assignments.append(
                        {
                            "batch_id": batch_id,
                            "observation_id": observation["observation_id"],
                            "provider_id": provider.provider_id,
                            "provider_record_id": record_id,
                            "expected_entity_id": entity["expected_entity_id"],
                            "entity_scenario": entity["entity_scenario"],
                            "source_scenario": scenario,
                            "round": round_index + 1,
                        }
                    )
                batch = POIObservationBatchV1.model_validate(
                    {
                        "schema_version": "poi-observation-batch/1.0",
                        "batch_id": batch_id,
                        "request_id": f"{dataset_id}_request_{len(batches) + 1:05d}",
                        "captured_at": captured_at,
                        "query_context": {
                            "domain": config.domain,
                            "language": config.language,
                            "location_text": config.location_text,
                            "center": config.center.model_dump(),
                            "radius_m": config.radius_m,
                        },
                        "observations": observations,
                        "within_batch_links": [],
                        "provider_errors": [],
                        "extensions": {
                            "country": "SG",
                            "synthetic": True,
                            "generator_version": GENERATOR_VERSION,
                            "producer": builder.settings.version,
                        },
                    }
                )
                # The exported pretty-printed file is sent as bytes to ingestion.
                if (
                    len(
                        (
                            json.dumps(
                                batch.model_dump(mode="json"),
                                ensure_ascii=False,
                                indent=2,
                                allow_nan=False,
                            )
                            + "\n"
                        ).encode("utf-8")
                    )
                    > 2 * 1024 * 1024
                ):
                    raise ValueError("Generated batch too large; reduce batch_size")
                batches.append(batch)
                calls.append(
                    {
                        "call_index": len(calls) + 1,
                        "batch_file": f"batches/{batch_id}.json",
                        "batch_id": batch_id,
                        "expected_idempotent_replay": False,
                    }
                )
    if config.include_replay:
        calls.append(
            {
                **calls[0],
                "call_index": len(calls) + 1,
                "expected_idempotent_replay": True,
            }
        )
    return SyntheticDataset(
        dataset_id, settings, entities, batches, expected_assignments, calls
    )


def _write_json(path: Path, value: object) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )


def _write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def write_dataset(dataset: SyntheticDataset, output: Path) -> dict:
    """Write to a NEW directory; never overwrite previous generated data."""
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
        entity_rows.append(
            {
                "expected_entity_id": entity["expected_entity_id"],
                "entity_number": entity["entity_number"],
                "entity_scenario": entity["entity_scenario"],
                "domain": entity["domain"],
                "subtype": entity["subtype"],
                "name": entity["name"],
                "address": entity["address"],
                **entity["coordinates"],
                "categories_json": _json(entity["categories"]),
            }
        )
    _write_csv(output / "observations.csv", observation_rows)
    _write_csv(output / "expected_entities.csv", entity_rows)
    _write_csv(output / "expected_assignments.csv", dataset.expected_assignments)
    _write_json(output / "ingestion_sequence.json", {"calls": dataset.calls})
    summary = {
        "generator_version": GENERATOR_VERSION,
        "dataset_id": dataset.dataset_id,
        "synthetic": True,
        "config": dataset.config,
        "counts": {
            "entities": len(dataset.entities),
            "provider_records": len(
                {
                    (r["provider_id"], r["provider_record_id"])
                    for r in dataset.expected_assignments
                }
            ),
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
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="New output directory; existing directories are never overwritten.",
    )
    args = parser.parse_args(argv)
    try:
        config = SyntheticConfig.model_validate_json(
            args.config.read_text(encoding="utf-8")
        )
        dataset = generate_dataset(config)
        summary = write_dataset(dataset, args.output)
    except (OSError, ValueError, RuntimeError) as exc:
        parser.exit(
            1,
            f"Generation failed: {exc}\nUse --output to choose a new directory if output already exists.\n",
        )
    print(
        f"Generated {summary['counts']['observations']} observations in "
        f"{summary['counts']['unique_batches']} batches."
    )
    print(f"Output: {args.output.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
