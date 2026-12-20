# WP6 POI Memory Demo

Keep `frontend/` beside `codebase/`. The SQLite tables update builds on the live ingestion demo. Apply it in the WP6 project root after the live ingestion update.

Use Node.js 20.19+ or 22.12+, npm, and uv with Python 3.12. From the project root, run:

```sh
cd codebase
uv sync --python 3.12
cd ../frontend
npm ci
npm run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). For a local production-build preview, run `npm run build` and `npm run preview`, then open [http://127.0.0.1:4173](http://127.0.0.1:4173).

## Live ingestion walkthrough

1. Choose **Repeated source + similar Yelp record** and click **Load & ingest**. The trace updates as WP6 validates the batch, resolves observations, and writes to SQLite. The milestone times are measured by the local demo bridge.
2. On a fresh database, two Google Maps observations converge on one POI and one source record. The Yelp observation appears under a second POI. Compare the actual provider record IDs, decision codes and assigned POI IDs in the trace. At the end, SQLite contains three observations, two source records and two POIs. Use **Play recorded trace** to step through the captured events at a visible pace without running ingestion again.
3. Ingest the same batch again. The original receipt and stored paths appear, with resolution and writes skipped for that run. For deduplication across batches, ingest **Example Café** first on a fresh database, then ingest the repeated-source fixture. Its Google Maps observations link to the existing POI.
4. Use **SQLite tables** to inspect up to 10 rows per table. In **Canonical POIs**, find the Google Maps place's `poi_id`. **Source records** shows the provider record linked to that ID. **Observations** shows both Google Maps observations and **Matching decisions** shows both assigned to the same `poi_id`. **Batch receipts** shows the committed batch. The selected preview refreshes after each ingest.

The default WP6 resolver matches the pair `(provider_id, provider_record_id)`. The demo groups by the POI ID supplied by that resolver, then reads the committed rows back from SQLite. The Yelp record remains separate even though its name and location are similar.

The demo database lives at `frontend/.runtime/poi-demo.sqlite3`. The bridge uses a fixed fixture clock so the historical observations remain searchable. For a fresh walkthrough, stop the demo, move `frontend/.runtime/` aside, and restart it.

## Integration overview

```mermaid
flowchart TD
    A["Demo loads a synthetic batch"] --> B["WP6 validates and resolves source identities"]
    C["Future MetaRec sends a provider batch"] -.-> B
    B --> D["SQLite commits POIs, sources and observations"]
    D --> F["Demo previews the SQLite tables"]
    D --> E["Read-only MCP returns search results"]
    E -.-> G["Future MetaRec retrieves saved POIs"]
```

The demo streams backend milestones over the local ingest endpoint. The WP6 ingestion service owns the transaction. The bridge uses read-only SQLite connections for storage confirmation and table previews. MCP retrieval remains available through the existing local search endpoint.
