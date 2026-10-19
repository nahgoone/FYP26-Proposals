# Steps 2–4 implementation review

## Delivered scope

- Step 2: ingestion/replay/validation/transaction policies, explicit resolver
  handoff, count semantics and bounded inputs.
- Step 3: repository operations plus atomic ingestion, exact-source identity
  baseline and a separate explicitly supplied decision-plan adapter.
- Step 4: live-evidence filtering, canonical field projection, explicit expiry
  cleanup, receipt retention, a data-preserving schema migration and consistent
  backup commands.
- Local search/ranking and MCP (step 5) were deferred by the project owner and
  are not included. No MCP dependency, server, client or adapter was added.

The five-table model and the codebase/docs, src, synthetic-data and tests folder
locations remain intact. No new automated test files were created in this
increment. Existing test files and synthetic snapshots were preserved.

## Verification performed

Direct Python and CLI exercises ran against disposable databases outside the
project's runtime folder. They verified the following observable behaviours:

| Scenario | Observed result |
| --- | --- |
| New valid batch | One complete commit, correct rows and structured receipt. |
| Equivalent JSON key order/defaults/UTC spelling | Same hash and replay; no extra rows. |
| Same batch ID, changed content | `BATCH_ID_CONFLICT`; no changes. |
| Invalid observation | Entire batch rejected, no partial rows. |
| Local-result feedback attempt | `SELF_INGEST_FORBIDDEN`. |
| Injected error after parent writes | Every row rolled back; sanitized error response. |
| Abrupt child-process exit during a write | Reopening the database found zero partial rows and integrity `ok`. |
| Two processes submitting the same batch | One original commit and one replay; one set of rows. |
| Same provider identity in a new batch | Linked to its original POI; new immutable observation retained. |
| Cross-domain identity reuse | Rejected; no source reassignment. |
| Explicit cross-provider plan | Valid supplied assignments accepted without claiming algorithmic matching. |
| Ambiguous decision | Evidence/decision retained with no selected POI. |
| Empty batch with provider errors | Committed zero-observation receipt and generic warning; raw provider message absent. |
| Some evidence expires | Older expired fields removed from the canonical projection; live name preserved. |
| Exact expiry boundary | Live one microsecond before expiry; excluded and eligible for cleanup at expiry. |
| Receipt surviving evidence cleanup | Original logical receipt still replayed with the replay flag changed. |
| Replay retention elapses and no evidence remains | Eligible receipt removed during explicit cleanup. |
| Nonexpiring observation | Remained after cleanup; supporting receipt retained. |
| Step 1 schema migration with existing data | Upgraded to version 1; original data preserved and old-version backup verified. |
| Repeated migration | Reported already current without changing the version. |
| Legacy receipt without digest | Replay refused as `LEGACY_BATCH_UNVERIFIABLE`. |
| Unrecognized schema | Migration refused; original objects and version preserved. |
| Read-only inspection of missing path | Failed without creating a database file. |
| Existing generated dataset | 120 observations across six batches/seven calls; final replay inserted nothing. |

The default resolver produced 40 provider-isolated POIs for the generated
20-entity/two-provider dataset. That is expected: cross-provider matching is
intentionally not claimed by this baseline. The independent grouping labels
were not used as a resolver or treated as measured matching accuracy.

SQLite integrity and foreign-key checks passed for the exercised committed and
recovered databases. Source compilation and wheel packaging were also checked;
the packaged SQL schema is present. These are focused correctness exercises,
not production load benchmarks or a complete evaluation of provider policies.

## Decisions and limitations to preserve

- Keep the explicit resolver interface when Kovan's matching implementation is
  added. Do not replace it with hard-coded fixture labels.
- Unknown/ambiguous identities remain separate/unresolved. The schema has no
  hard-merge audit ledger; non-null merge audit IDs are refused.
- Canonical cache rows may retain expired values until cleanup. Any future search
  implementation must project from `Repository.live_evidence`, which excludes
  expired observations immediately, rather than returning cached POI fields alone.
- Canonical field selection currently means newest nonempty, present, still-live
  evidence. It does not use provider trust weighting or interpret an explicit
  null as an instruction to erase an older live field.
- A 90-day receipt horizon is a project choice, with extension for longer-lived
  evidence. It is not a statement of provider licensing permission.
- Cleanup is manual. Logical deletion does not scrub existing SQLite free pages,
  previous backups or external copies. No silent automatic purge is scheduled.
- The original producer/source extension boundary still requires minimization:
  credentials, user profiles and raw provider payloads must not be supplied.
- The CLI's `--as-of` clock is intended for explicitly labelled historical fixture
  demonstrations. Normal operation should use the real UTC clock.
- Restore backups to a new path with application/viewer connections closed;
  migration and `db-info` can then inspect that copy without replacing live data.
