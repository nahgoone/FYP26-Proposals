# Worked example: two small batches through the staged resolver

All records here are invented. Nothing comes from a real provider.

## The input

- `example-batch-1.json`: one Google record for "Example Noodle House".
- `example-batch-2.json`: three records.
  1. The same Google listing again (same listing ID).
  2. A Yelp listing with the same name and address, 11 m away.
  3. Another Yelp listing with the same name, 11 m away, but its address has a
     unit (`#02-05`) that the stored listings do not have.

Both batches say `"country": "SG"` in `extensions`. The producer writes this
label. The matching always reads addresses and phones as Singapore ones.

## What happens

| Record | Rule | Outcome | Place |
| --- | --- | --- | --- |
| Batch 1, Google | R4: nothing found nearby or by name, address, postcode or phone | new place | `poi_0001` |
| Batch 2, Google again | R1: this exact listing is already stored | same place | `poi_0001` |
| Batch 2, Yelp | R5: one candidate passes; name, address and location agree | same place | `poi_0001` |
| Batch 2, Yelp with a unit | R8: one candidate left, but a unit on one side only means not enough proof | not sure | `poi_0002`, status `unresolved` |

## `walkthrough.json`

For each batch it has four parts:

- `lookups`: every question the resolver asked storage, in order, with the
  places it got back. Repeats are listed once. Records from earlier in the same
  batch are not asked for. The resolver keeps them in memory until the whole
  batch is decided, because ingestion writes only after the plan is complete.
- `decisions`: the rule, outcome and place for each record.
- `plan`: the plan in the shared format. It contains:
  - `assignments`, where `confidence` is empty because no score is made;
  - `new_pois`;
  - one audit record per decision. Audit records hold distances in metres, but
    no names or addresses;
  - `match_index`, the cleaned keys and the cleaned record that storage keeps
    so it can answer the lookups. Unlike the audit records, this does hold
    names and addresses, so it must be deleted along with the record it came
    from.
- `stored_afterwards`: the places and their listings after storage wrote the
  plan.

The storage used here is an in-memory stand-in (`student-a-checks/harness.py`).
To rebuild and compare, run `python student-a-checks/check_example.py` from the
repository root.

With the proposed storage changes (schema version 2, see
`docs/student-a-proposals.md`), ingestion stores this plan as it is:
`student-a-checks/check_ingestion.py` runs both batches through `ingest_batch`
on a temporary database. Without those changes, ingestion refuses the plan.
