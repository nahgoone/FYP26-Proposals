# Project structure and imports

These folder choices were specified by the project owner on 19 October 2026.
Preserve them in subsequent implementation steps.

- `codebase/` is the implementation root. Keep `docs/`, `src/`,
  `synthetic-data/` and `tests/` directly inside it.
- `src/` is the Python application package. Do not add a `src/wp6/` wrapper.
  Use imports such as `from src.models.contracts import POIObservationBatchV1`.
- All application code, including SQLite storage and MCP code, belongs under
  `src/`. Keep SQL schema and connection/repository modules under `src/db/`;
  put the server, client and tool handlers under `src/mcp/`.
  Keep batch ingestion under `src/ingestion/`, matching under `src/resolution/`
  and local search/ranking under `src/retrieval/`. Shared contracts remain in
  `src/models/`; retention is shared storage logic in `src/db/retention.py`.
- Do not create a generic `src/tools/` or a combined validation/deduplication/
  idempotency package. Validation belongs to contracts/service boundaries,
  matching to resolution, and replay protection to the ingestion transaction.
- Local SQLite files default to `src/db/runtime/`, ignored by Git.
- Keep synthetic generation code, settings, fixtures and output under
  `synthetic-data/`. This hyphenated directory is a script/data folder, not a
  Python import package. The application must not import the generator.
- Keep dependency and build configuration at `codebase/`: `pyproject.toml`,
  `uv.lock`, and any future `requirements*.txt`. Dependencies are currently
  declared in `pyproject.toml`, so no separate requirements file is needed.
- `*.egg-info/` is generated packaging metadata. Do not place or commit it
  under `src/`; the current build configuration generates it at `codebase/`.
- Update imports, resource lookups, fixture paths, commands and documentation
  together when renaming a module or folder. Run commands from `codebase/`.
- Run `uv sync --python 3.12` before application commands.
- Do not add automated test files or pytest instructions. Validate changes with
  direct temporary-database exercises outside the deliverable.
- Local read-only retrieval and MCP are authorized. Keep MCP read-only;
  ingestion remains a separate backend API. MetaRec integration is separate.
- Deliver new/changed files as an update bundle when edits are limited. Do not
  regenerate the whole project for a small change.
- Keep the main README as incremental project documentation. Avoid conversation
  history, task-step narration and repeated wholesale rewrites.

The current implementation includes steps 1–4: contracts, connections, version-1
schema/migration, repository, atomic ingestion, a conservative source-identity
resolver, explicit-plan handoff and manual expiry cleanup. Local retrieval, a
read-only stdio MCP server and a local client are also implemented. Policies are
in `docs/ingestion-and-retention.md`; search contracts/operation are in
`docs/local-search.md`; package boundaries are in `docs/code-structure.md`.
MetaRec application integration is not yet implemented.
Never substitute fake cross-provider matches for Kovan's resolver; use explicitly
supplied plans for integration.
