# Student A proposals: changes to existing files

This page lists every change that Student A's branch (second commit) makes to
existing files, so that the staged resolver's plans can be stored. Each change
is marked in the code with a `# Student A proposal (commit 2)` comment, which
shows the original line where one was replaced. Zong Han decides what to keep.

The first commit added new files only (`src/resolution/staged/`,
`src/producer/`, `docs/matching.md`, the worked example and
`student-a-checks/`). How the matching decides is described in
[matching.md](matching.md). Section numbers such as "Part A 11.2" refer to the
Match Guide, Part A.

## Summary

| #   | Change                                                                     | Why                                                                                                                                                                                                                   | Files                                                                                                                           |
| --- | -------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| 1   | `confidence` may be empty (null)                                           | The matching makes no score; the decision word and its audit record explain it (the supervisor's decision).                                                                                                           | `models/contracts.py`, `db/schema.sql`                                                                                          |
| 2   | An unsure ("ambiguous") record gets its own place with status `unresolved` | Part A 11.2: an unsure record is kept as its own place, so the same listing coming back is recognised (rule R1) and a reviewer can join it later. The WP6 brief also says ambiguous records create separate entities. | `models/contracts.py`, `models/resolution.py`, `db/schema.sql`, `db/repository.py`, `db/retention.py`, `ingestion/service.py`   |
| 3   | A decision may select a stored place of another domain (minimum change)    | The same real place can be found by a hotel search and an attraction search (Part A 4 and 8.2). **Waiting for the supervisor's confirmation.**                                                                        | `ingestion/service.py`, `resolution/resolvers.py`                                                                               |
| 4   | An audit record for every decision                                         | WP6 brief, section 3 (reversible merge audit); Part A 11.4.                                                                                                                                                           | `models/resolution.py`, `db/schema.sql`, `db/repository.py`, `ingestion/service.py`                                             |
| 5   | The matching lookups and the match index                                   | Part A's six searches need more than "who owns this listing ID". This answers the existing note in `models/resolution.py` ("agree the additional read-only candidate lookups").                                       | `models/resolution.py`, `db/schema.sql`, new `db/match_index.py`, `db/repository.py`, `db/retention.py`, `ingestion/service.py` |
| —   | Schema version 2 and its upgrade                                           | Changes 1, 2, 4 and 5 change the database.                                                                                                                                                                            | `db/schema.sql`, `db/migrations.py`, `__main__.py`                                                                              |
| —   | Tests, export and documentation                                            | Keep all existing tests passing; make the new resolver importable; describe the changes.                                                                                                                              | 3 test files, `resolution/__init__.py`, `README.md`, 3 docs                                                                     |

## 1. Empty confidence

- `models/contracts.py`, `ObservationDecisionV1.confidence`: `float` from 0 to 1,
  **or None**. The key is still required, so a resolver states it explicitly.
- `db/schema.sql`, `observation_decisions.confidence`: `NULL` allowed; the 0–1
  check stays for numbers.
- The exact-ID resolver still sends `1.0`.

## 2. A place for unsure records

- `db/schema.sql`, `pois`: new columns `status` (`normal` by default, or
  `unresolved`) and `possible_duplicate_of` (rule R8 records the place an unsure
  record might duplicate; it is used only by the switched-off possible-duplicate
  rule). No foreign key, so cleanup can still delete either place.
- `models/resolution.py`, `NewPOI`: `status` and `possible_duplicate_of`, with
  defaults, so existing plans stay valid.
- `models/contracts.py`, the decision check: only `rejected` must select no
  place. `ambiguous` may select one.
- `db/schema.sql`, the `observation_decisions` check: `decision <> 'rejected' OR
poi_id IS NULL` (was: ambiguous or rejected).
- `ingestion/service.py`, `_validate_plan`: an `ambiguous` decision may select a
  place only if that place is `unresolved` (new in this plan or already stored).
  An `ambiguous` decision with no place is still accepted, as before.
- `ingestion/service.py`, counts: an `ambiguous` decision is not counted as
  "linked to existing".
- `db/repository.py`, `insert_poi`: writes the status (defaults keep old calls
  working); new `poi_status`.
- `db/retention.py`, `purge_expired`: a listing whose live record has an
  `ambiguous` decision keeps its link to its unresolved place. Without this,
  cleanup would cut the place off from its listing while the record is live.
- Not changed: `live_evidence` and local search still leave out `ambiguous`
  decisions, so an unresolved place is not shown in search (open question 3).

**An alternative Zong Han may prefer.** The `ambiguous` decision could keep no
place, as today, and only the listing (`poi_sources`) would be linked to the
unresolved place. Rule R1 would still find the place when the listing comes
back, and the existing decision check, model check and their tests would stay
as they are. The cost is one extra plan field to tell ingestion which new place
belongs to which unsure record, because ingestion currently finds a new place's
first record through its decision. The branch implements the first way,
because Part A 11.2 and the design plan link the decision to the place.

## 3. Matches across domains (minimum change)

- `ingestion/service.py`, `_validate_plan`: a decision may select a stored place
  whose domain differs from the batch's. A new place still gets the batch's
  domain, and a place keeps its first domain, so search by domain shows it only
  under that domain.
- `resolution/resolvers.py`, `SourceIdentityResolver`: a listing already stored
  under another domain reuses its place instead of failing the whole batch.
- A fuller change would let a place carry several domains (a table and a search
  change). **Waiting for the supervisor's confirmation** of either.

## 4. Audit records

- `db/schema.sql`: new table `poi_merge_audit`: audit ID, batch, record, chosen
  place, decision word, outcome, rule, reason code, candidate places, policy
  version, the full decision (evidence words per candidate, boxes, failed
  safeguards, searches), time, and empty `reviewer_action`, `reviewed_at`,
  `undone_by_audit_id` columns for a later review and undo step.
- It holds **no names, addresses, map points or ratings**: audit records are kept
  permanently, while those values expire. It has no foreign keys, so cleanup
  never has to delete it. It does keep distances in metres (for example 11.12),
  as agreed; a setting can leave them out (`audit_keeps_distances`).
- `observation_decisions.merge_audit_id` now refers to it (foreign key).
- `models/resolution.py`: `MergeAuditRecord`; `ResolutionPlan.audits` (optional).
- `ingestion/service.py`, `_validate_plan`: each `merge_audit_id` must name
  exactly one audit record of the plan, for the same record and place; every
  audit record must be used; an audit ID already stored is refused. Before,
  any merge-audit ID was refused.
- `ingestion/service.py`, writing: audit records are saved in the same
  transaction, before the decisions that refer to them.

## 5. The matching lookups and the match index

- `models/resolution.py`: `MatchingView` lists the 14 read-only lookups the
  staged resolver uses, on top of the existing two. The exact-ID resolver still
  needs only `ResolutionView`.
- `db/repository.py`, `ResolverView`: implements them, through the new
  `db/match_index.py`.
- `db/schema.sql`: new table `poi_match_index`, one row per stored record: the
  cleaned keys (name, house number and street, postcode, phone, website,
  point, backup key) with indexes, and the cleaned copy of the listing. The
  matching makes the keys (cleaning stays in `src/resolution/`); storage only
  saves and searches them.
- `models/resolution.py`: `MatchIndexEntry`; `ResolutionPlan.match_index`
  (optional).
- `ingestion/service.py`: each entry must belong to a record of the batch, with
  that record's listing and the place its decision selected; at most one per
  record. Rows are saved after their records.
- `db/retention.py`, `purge_expired`: index rows hold names and addresses, so
  they are deleted with their record, before it.
- `db/match_index.py` imports the matching's own cleaning and comparison
  functions, so the database and the in-memory index give the same answers.
  Trusted other names and verified-different pairs have no table yet (no
  provider sends them), so those lookups return nothing.
- **Update (commit 7), `db/match_index.py` only:** faster lookups (saving 100
  records with 700 stored: 23 seconds before, 0.3 after, on one computer); the
  newest `observed_at` counts, not the batch loaded last; and listings emptied
  by the end-of-project clear are skipped. No table, column or index changed.
  The copy in `bundle_json` has one new value, `seen_at`.
- **Update (commit 9):** the column `fallback_key` is now filled for every
  record with a name and a map point (before, always empty). The key has five
  parts: provider, name, map point, unit and category (Part A 8.1). It holds the
  name, so the end-of-project clear must empty it for Google and Yelp rows.
  **Still to build in storage before a record without a listing ID can come in:**
  `provider_record_id` may be null in `models/contracts.py`,
  `models/resolution.py`, `ingestion/service.py`, `db/repository.py`,
  `db/schema.sql` and `db/retention.py`, and such a listing gets its own row.
  Until then the producer leaves these items out, so nothing changes for you.

## 6. Unresolved places in the local search (commit 8)

- Why: many unresolved places are real places. The supervisor decided that the
  search returns them, with a sign that we are not sure (Part A 11.6). Before,
  such a place was hidden at first and appeared, without a sign, once its record
  came back.
- `models/search.py`, `LocalPOIItemV1`: one new field, `status` (`normal` or
  `unresolved`). It is read from `pois.status`, never from the decision word.
- `retrieval/search.py`: only `rejected` decisions are left out now.
- The MCP server needs no change: it builds its output schema from the model.
  A client that keeps its own copy of the old schema must add the field.
- To drop it: remove the field and restore the marked original line.

## Schema version 2 and its upgrade

- `db/schema.sql` is now the only maintained SQL schema and creates version 2
  for new databases. The historical SQL snapshot has been removed.
- `db/migrations.py` uses frozen structural fingerprints and expected indexes
  to check legacy layouts; version 0 goes to 1, then 1 to 2, in one transaction.
  SQLite cannot change a column rule in place, so `observation_decisions` is
  rebuilt and its rows copied. The destination layout is checked against the
  current SQL file.
- Migration preserves rows but does not reconstruct old match-index entries or
  audit history. A clean database and staged reingestion are preferred for
  synthetic experiments.
- `__main__.py`: reports the schema version from `migrations.py` instead of a
  fixed `1`, and `migrate-db` backs up older databases before upgrading.

## Tests changed

Four existing test cases relied on rules that this commit changes. Each edit is
marked in the test file with the original line.

| Test                                                                                               | Change                                                                                |
| -------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| `test_connection.py::test_memory_connections_do_not_create_a_file`                                 | expects seven tables (two new)                                                        |
| `test_database.py::test_exactly_five_tables_and_foreign_keys_enabled`                              | expects seven tables (the test name is kept)                                          |
| `test_contracts.py::test_unresolved_decision_accepts_null_poi_and_rejects_selected_poi[ambiguous]` | an `ambiguous` decision that selects a place is now accepted; `rejected` still raises |
| `test_database.py::test_invalid_decisions_are_rejected`                                            | the first invalid case is `rejected` with a place (was `ambiguous` with a place)      |

No test files were added. The new storage behaviour is exercised by
`student-a-checks/check_ingestion.py` on temporary databases, outside the
delivered package.

## How it was checked

- All 85 existing tests pass (4 edited as above), on Python 3.12 and 3.13.
- `student-a-checks/run_all.py`: all check scripts as expected, including
  `check_ingestion.py` (the worked example through `ingest_batch`, the plan
  rules, the same listing in another domain, the exact-ID resolver, upgrading
  version 0 and 1 databases, and expiry cleanup).
- Outside the repository (real provider data is not committed): every batch of
  both earlier test runs went through `ingest_batch` and a real SQLite file and
  gave exactly the same decisions and places as the in-memory runs, with every
  record given a place, one audit record and one index row each.

## Open questions

1. Decision and status words: `exact_provider_id`, `match`, `new_entity`,
   `ambiguous`; `normal` / `unresolved`.
2. Matches across domains: minimum change, or places with several domains?
3. (Settled by the supervisor: yes, with a sign, see change 6. Still open: is
   the field `status` right?)
4. (Settled: yes.) May audit records keep distances (for example "52 m apart")?
5. Change 2: this way, or the alternative above?

## Removing a change

Each change can be dropped on its own, except that changes 2, 4 and 5 need
schema version 2. To drop change 2, for example: restore the marked original
lines in `contracts.py`, `schema.sql` (decision check), `service.py`,
`retention.py` and the two tests, and remove `status` and
`possible_duplicate_of` from `pois`, `NewPOI` and `insert_poi`. The staged
resolver would then need the alternative above.
