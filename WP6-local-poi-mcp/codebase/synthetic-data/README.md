# Synthetic data and fixed fixtures

Run commands from `codebase/`, after `uv sync --python 3.12`.

The generator is development code, not part of the production application.
It creates an independent set of fictional places, simulates provider-shaped
results, passes them through the current WP6 producer's mappers, and validates
each output against `POIObservationBatchV1`. No live API, MetaRec access or
database is needed. WP6 itself never imports this script.

All business names, address/postcode combinations and map points are invented
for testing, rather than verified places. The coordinates are distributed
around Singapore neighbourhoods, not geocoded to real addresses. IDs are
synthetic, links use `example.invalid`, and phone numbers are omitted. Do not
interpret any record as a genuine provider listing.

## Run the generator

```sh
uv run python synthetic-data/generate_synthetic.py --output synthetic-data/generated/run_001
```

Select a profile using `--config`; always choose a new output directory.

```sh
uv run python synthetic-data/generate_synthetic.py --config synthetic-data/configs/evaluation-restaurants.json --output synthetic-data/generated/restaurants_001
```

| Config in `configs/`          | Providers         | Truth places | Rounds | Observations | Unique batches |
| ----------------------------- | ----------------- | -----------: | -----: | -----------: | -------------: |
| `synthetic.json` (default)    | Google Maps, Yelp |           20 |      3 |          120 |              6 |
| `demo.json`                   | Google Maps, Yelp |           10 |      2 |           40 |              4 |
| `evaluation-restaurants.json` | Google Maps, Yelp |          150 |      2 |          600 |              8 |
| `evaluation-hotels.json`      | Google Maps, OSM  |          100 |      2 |          400 |              4 |
| `evaluation-attractions.json` | Google Maps, OSM  |          100 |      2 |          400 |              4 |
| `performance.json`            | Google Maps, Yelp |        1,000 |      1 |        2,000 |             20 |

Each profile also contains one replay call, which references an existing batch
and adds no observation. Generated output defaults to
`synthetic-data/generated/synthetic/`; the generated directory should be
ignored by Git. Existing directories are always refused rather than overwritten.
The demo snapshot is committed separately at `fixtures/realistic_demo/`.
Recreate it in a new generated directory with the same profile/seed when needed.

## Provider-specific simulation

- Google Maps has a synthetic `place_id`, one category, address and map point
  where available, business URL, rating, reviews and raw price text.
- Yelp is restaurant-only in this project. A synthetic encoded ID and slug are
  supplied to the actual mapper; the listing link is not a business website.
  Address and coordinates are optional under the current producer contract.
- OpenStreetMap is used with hotels and attractions. Native IDs are simulated
  numeric way IDs parsed from links; addresses omit the unit and postcode as in
  the current adapter. Ratings and reviews are null; hotel stars are a class
  rather than a rating. OSM observations use permanent retention.
- XHS is excluded from the POI observation format in v1.

Fields that the provider does not supply are left absent/null, never filled
from another source or inferred from the query centre. The real producer
calculates field presence, payload hashes and provider-specific extensions;
price level stays null pending a pinned mapping. Simulated refreshes alter
review counts (Google/Yelp) or opening hours (OSM) for alternating records;
the others keep the same raw-payload hash. Project-use retention has no
expiry by default, matching the current producer. For expiry experiments set
`retention_days` to a positive integer; this only affects project-use records.

## Configuration

| Setting                                 | Meaning                                                                                                                                           |
| --------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| `seed`                                  | Deterministic pseudo-random seed; same config, generator and dependencies reproduce the same files.                                               |
| `entity_count`, `rounds`                | Number of distinct truth places (1–10,000) and collection rounds (1–100).                                                                         |
| `start_at`, `round_interval_hours`      | Fixed start timestamp and interval. No wall-clock dependency.                                                                                     |
| `retention_days`                        | Optional experimental project-use expiry, otherwise null.                                                                                         |
| `domain`, `language`, `location_text`   | Batch query context. The domain must agree with the provider tools.                                                                               |
| `center`, `radius_m`, `postcode_prefix` | Geographic distribution and fictitious Singapore six-digit postcodes.                                                                             |
| `coordinate_jitter_m`                   | Maximum source position jitter around the underlying point (separate from the deliberate location-conflict scenario).                             |
| `missing_field_probability`             | Independent chance of dropping supported optional raw fields. OSM point remains present.                                                          |
| `challenge_probability`                 | Chance of deliberately changing evidence on a later provider's observation of an entity.                                                          |
| `scenario_overrides`                    | Explicit per-provider, one-based entity-number scenario. Overrides take precedence over random challenges; optional field omission still applies. |
| `batch_size`                            | Maximum observations per single-provider batch, 1–250; larger datasets are automatically split.                                                   |
| `include_same_name_entities`            | First two distinct places have the same name but different addresses/locations. Requires at least two places.                                     |
| `include_replay`                        | Append an ingestion call referencing the exact first batch.                                                                                       |
| `providers`                             | Provider ID, actual tool name and unique observation-ID prefix.                                                                                   |

Scenarios: `clean` (no deliberate conflict), `missing_unit` (only for an
entity with a unit), `missing_location` (no address or, except OSM, coordinates),
`address_conflict` (wrong house number), `location_conflict` (shifted point)
and `name_variation` (altered name). Even a clean observation may have missing
optional evidence or different capitalization and address abbreviations.
Provider record IDs remain stable across rounds within the generated dataset.
The complete settings and generator version define the ID namespace: changing
the config creates a new experiment, not a refresh of an existing dataset.

## Output files

| File                       | Purpose                                                                                       |
| -------------------------- | --------------------------------------------------------------------------------------------- |
| `batches/*.json`           | Actual normalized producer-output payloads, suitable as ingester inputs.                      |
| `ingestion_sequence.json`  | Ordered calls; includes the replay reference.                                                 |
| `observations.csv`         | Flattened observation fields for spreadsheet inspection, with JSON columns for nested values. |
| `expected_entities.csv`    | Independent fictional ground truth, including same-name branches.                             |
| `expected_assignments.csv` | Maps each batch/observation key to a truth entity, provider and scenario.                     |
| `dataset_summary.json`     | Complete profile, dataset namespace, version and counts.                                      |

**Ground truth is not a resolver decision.** The expected entity IDs are labels
and never enter the ingestion batches. A matched POI should contain observations
from the same truth entity; two branches with different truth IDs must not be
merged. Incomplete/conflicting evidence may legitimately result in separate
unresolved POIs. Evaluate false merges and split truth groups separately from
abstentions rather than assuming every provider view must be merged. This is a
repeatable synthetic experiment, not evidence of real-world provider accuracy.

## Ingestion and evaluation

For the small demo, select the four batches in the frontend in order, then
reselect the first to check replay. The frontend invokes the real staged
resolver and SQLite ingester. See `fixtures/realistic_demo/README.md`.

For generated evaluation/scale profiles, the following development-only
example uses the actual staged resolver explicitly (the generic ingestion
entry point may otherwise use the conservative provider-ID resolver).
It creates a fresh temporary database, ingests calls in manifest order and
prints receipts and stored decision counts. Change the dataset directory
to match your output. A fixed experimental clock after capture avoids using
the current date for historical fixtures.

```python
import json
import tempfile
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path

from src.db.connection import connect_db, initialize_database
from src.ingestion import ingest_batch
from src.resolution.staged import StagedResolver

dataset = Path("synthetic-data/generated/restaurants_001")
calls = json.loads((dataset / "ingestion_sequence.json").read_text())["calls"]
now = max(datetime.fromisoformat(json.loads(
    (dataset / call["batch_file"]).read_text())["captured_at"])
    for call in calls) + timedelta(seconds=1)

with tempfile.TemporaryDirectory() as folder:
    db = Path(folder) / "experiment.sqlite3"
    with closing(connect_db(db)) as connection:
        initialize_database(connection)
    for call in calls:
        receipt = ingest_batch((dataset / call["batch_file"]).read_bytes(),
                               db, resolver=StagedResolver(), now=now)
        print(receipt.batch_id, receipt.status, receipt.counts)
        if receipt.status != "committed":
            raise RuntimeError(receipt.errors)
    with closing(connect_db(db)) as connection:
        print([tuple(row) for row in connection.execute(
            "SELECT decision, COUNT(*) FROM observation_decisions GROUP BY decision")])
```

Run that Python example with `uv run python` from `codebase/`, or save it
as a development script under `synthetic-data/`. For larger profiles, measure
ingestion separately from generation; the configured size is not a latency
benchmark.

## Fixed fixtures

| File/folder                       | Meaning                                                                                   |
| --------------------------------- | ----------------------------------------------------------------------------------------- |
| `fixtures/example_batch.json`     | Original Google example for Example Cafe.                                                 |
| `fixtures/yelp_batch.json`        | Original Yelp view of the same cafe.                                                      |
| `fixtures/same_name_batch.json`   | Two distinct places with identical names.                                                 |
| `fixtures/expected_fixtures.json` | Independent labels and replay sequence for the original fixtures, not an ingestion batch. |
| `fixtures/staged_example/`        | Kovan's two worked-example batches, walkthrough and explanatory README.                   |
| `fixtures/realistic_demo/`        | New generated small demo snapshot with independent labels and a manifest.                 |

The original fixed fixtures and staged examples are unchanged and still useful
for regression checks. Historical fixture hashes remain illustrative; new
generated data uses the actual producer's SHA-256 digest of simulated raw
evidence. All timestamps are deliberately fixed.
