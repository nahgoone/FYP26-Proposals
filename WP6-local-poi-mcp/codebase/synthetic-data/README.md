# Synthetic data and fixed fixtures

Run all commands from the `codebase/` root folder, after `uv sync --python 3.12`.

```sh
uv run python synthetic-data/generate_synthetic.py --output synthetic-data/generated/run_003
```

The generator is development code inside `synthetic-data/`, separate from `src/`.
It imports the real `POIObservationBatchV1` Pydantic contract to validate every
batch before exporting it. The application never needs to import this script.
It makes no online-provider calls and does not connect to SQLite.

## Folders

| Location | Purpose |
| --- | --- |
| `generate_synthetic.py` | Executable generator. |
| `configs/synthetic.json` | Default generation settings. |
| `fixtures/` | Small, hand-authored inputs and expected labels for focused tests. |
| `generated/` | Generator outputs, ignored by Git. |

## Configuration

Edit `synthetic-data/configs/synthetic.json` and save before running the generator.

| Setting | Default | Meaning |
| --- | --- | --- |
| `seed` | `42` | Controls reproducible random choices. |
| `entity_count` | `20` | Number of fictional real-world POIs. Each provider reports each POI. |
| `rounds` | `3` | Repeated collection rounds. Each round creates one batch per provider. |
| `start_at` | `2026-10-19T00:00:00Z` | Fixed start time; the current clock is never used. |
| `round_interval_hours` | `24` | Time between collection rounds. |
| `retention_days` | `30` | Sets observation expiry relative to observation time. This is a dataset setting, not a finalized provider retention policy. |
| `domain` | `restaurant` | Ingestion query domain. |
| `language` | `en` | Query-context language. |
| `location_text` | `Synthetic Singapore test area` | Fictitious query-context label. |
| `center` | Latitude `1.333`, longitude `103.742` | Centre of the synthetic geographic distribution. |
| `radius_m` | `2000` | Entity distribution radius and query-context radius. Provider jitter may move a report slightly beyond the radius. |
| `coordinate_jitter_m` | `15` | Maximum coordinate variation per provider record. |
| `missing_field_probability` | `0.2` | Independent omission probability for address, coordinates, categories, URL, rating and review count in a source payload. |
| `include_same_name_entities` | `true` | Gives the first two distinct POIs the same name, with different addresses and locations. Requires at least two entities. |
| `include_replay` | `true` | Appends another call referencing the exact first batch file. |
| `providers` | Google Maps and Yelp adapters | Provider ID, tool name and observation-ID prefix. Provider IDs and prefixes must be unique. |

To use a different settings file or output directory:

```sh
uv run python synthetic-data/generate_synthetic.py --config synthetic-data/configs/synthetic.json --output synthetic-data/generated/run_002
```

The default output is `synthetic-data/generated/synthetic/`, already present in this
upload. The command above chooses a new directory. Existing directories are
never overwritten. Pick a new directory when running again. Config overrides
and output overrides are relative to the current terminal directory; the default
paths are relative to this script. Use the same Python/dependency versions and
settings for byte-for-byte reproducibility. `dataset_summary.json` records the
generator version and settings. `uv.lock` records the dependency versions.

## Output files

| File | Contents and use |
| --- | --- |
| `batches/*.json` | Valid `POIObservationBatchV1` inputs. Feed each file to the future ingestion service. Each batch contains one provider's records. |
| `ingestion_sequence.json` | Ordered calls referencing batch files. The last call reuses the first batch when replay is enabled. Includes expected replay flags for later testing. |
| `observations.csv` | Flattened observations for inspection in a spreadsheet. Coordinates become latitude/longitude columns; categories, presence and extensions use JSON text columns. Empty CSV cells represent nulls. |
| `expected_entities.csv` | The fictional entities defined before provider views are created. These form the independent grouping reference. |
| `expected_assignments.csv` | Maps each `(batch_id, observation_id)` to an `expected_entity_id`. |
| `dataset_summary.json` | Counts, generator version, deterministic dataset ID and generation settings. |

The default produces:

- 20 fictional entities;
- 40 provider identities, each observed across three rounds;
- 6 unique ingestion batches and 120 observations;
- 7 ordered calls including one exact replay.

The replay creates no additional batch file and no additional expected assignment
rows. Later ingestion must return the original outcome without duplicating stored
records. The generator does not itself implement or verify that database behaviour.

Existing snapshots are included at `synthetic-data/generated/synthetic/` and
`synthetic-data/generated/synthetic2/`. Generated files remain
ignored by Git; it is enough to commit the script, config and fixed fixtures to
recreate them. No real business names, provider responses, reviews or contact
information are used. URLs use `example.invalid`; phone and price level remain null.

## Scenarios and expected groupings

| Scenario | How the generated dataset represents it |
| --- | --- |
| Cross-provider duplicate | Google and Yelp views of one entity have different provider IDs and record IDs, with variations in case, address abbreviation and coordinates. Their truth label is the same. |
| Cross-run repeat | The same provider record keeps its provider-record ID and observation ID in later batches. Batch IDs and timestamps differ. |
| Unchanged source | Alternate provider records keep identical simulated payload hashes across rounds. |
| Refreshed source | The other records change their review count, or name when review count is absent. Their hashes change. |
| Missing optional fields | Source payloads omit some optional fields. Pydantic serializes normalized defaults as null or empty lists, while `field_presence` preserves the source's original keys. |
| Same name, different place | Two independent entities share a name but retain distinct labels, addresses and locations. Matching names alone should not force a merge. |
| Exact replay | The call sequence references precisely the same batch file again, with the same batch ID and contents. |

`expected_entity_id` is an evaluation label, **not** a database `poi_id` and not an
ingestion field. A correct resolver may choose different actual POI identifiers.
Compare grouping membership rather than requiring identical ID strings. The
generator does not run the matcher to produce its expected answers.

Expected labels describe the known identity in this fictional universe. They do
not prescribe confidence values, merge-audit IDs or decision labels. With weak or
missing evidence, a matcher may appropriately abstain; evaluate that separately
from a mistaken merge. These datasets do not establish real-world matching quality.

The hash covers the simulated source payload plus provider identity. It excludes
collection timestamps so an unchanged record retains its hash across rounds.
Raw source payloads are not persisted. Dataset IDs include a digest of the complete
config and generator version, so different settings use a different ID namespace.

## Fixed fixtures

| File | Meaning |
| --- | --- |
| `fixtures/example_batch.json` | Original Google example for Example Cafe. |
| `fixtures/yelp_batch.json` | Yelp observation of that same cafe, with a different source identity and slight field variations. |
| `fixtures/same_name_batch.json` | Two different places with identical names and different addresses/coordinates. Optional values include nulls. |
| `fixtures/expected_fixtures.json` | Ordered fixture calls, one exact replay and four observation-to-entity evaluation labels. This file is not an ingestion batch. |

Fixture hashes are illustrative strings inherited from the example style, not
cryptographic claims about original provider responses. In contrast, the generator
computes real SHA-256 digests of its simulated payloads. The historical fixture
timestamps intentionally remain fixed and are unrelated to today's date.

Use the operational commands in `../README.md` to initialise, ingest and inspect SQLite.
