import React, { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ArrowDownToLine,
  ArrowRightLeft,
  Check,
  ChevronDown,
  Database,
  FileJson,
  Layers3,
  MapPin,
  Table2,
  GitMerge,
  ClipboardList,
  ListFilter,
  ReceiptText,
} from "lucide-react";
import IngestionTrace from "./IngestionTrace";
import "./styles.css";

const tablePreviews = [
  {
    name: "pois",
    label: "Canonical POIs",
    keys: ["poi_id"],
    Icon: MapPin,
    hint: "Places, including unresolved candidates kept separately.",
  },
  {
    name: "poi_sources",
    label: "Source records",
    keys: ["provider_id", "provider_record_id"],
    Icon: Layers3,
    hint: "Provider record identities and the POIs they link to.",
  },
  {
    name: "poi_observations",
    label: "Observations",
    keys: ["batch_id", "observation_id"],
    Icon: FileJson,
    hint: "Individual provider observations retained for each batch.",
  },
  {
    name: "observation_decisions",
    label: "Matching decisions",
    keys: ["batch_id", "observation_id"],
    Icon: GitMerge,
    hint: "Actual resolver assignments. A NULL confidence is intentional for deterministic rules.",
  },
  {
    name: "poi_merge_audit",
    label: "Merge audit",
    keys: ["audit_id"],
    Icon: ClipboardList,
    hint: "Stored rule, reason and policy version for each matching decision.",
  },
  {
    name: "poi_match_index",
    label: "Match index",
    keys: ["batch_id", "observation_id"],
    Icon: ListFilter,
    hint: "Searchable normalized source evidence used by the resolver.",
  },
  {
    name: "receipts",
    label: "Batch receipts",
    keys: ["batch_id"],
    Icon: ReceiptText,
    hint: "The stored receipt for each committed batch.",
  },
];

async function api(endpoint, parameters, options) {
  const url = new URL("/api/" + endpoint, window.location.origin);
  url.search = new URLSearchParams(parameters);
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok || result.error) {
    throw new Error(
      result.error?.message ||
        result.message ||
        "WP6 could not complete the request.",
    );
  }
  return result;
}

async function streamIngest(fixture, onEvent) {
  const parameters = new URLSearchParams({ fixture });
  const response = await fetch("/api/ingest?" + parameters, {
    method: "POST",
    headers: { "x-wp6-demo": "1" },
  });
  if (!response.ok) {
    const result = await response.json();
    throw new Error(result.message || "The ingestion request failed.");
  }

  let pending = "";
  let completed = false;
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      pending += value;
      const lines = pending.split("\n");
      pending = lines.pop();
      for (const line of lines) {
        if (!line.trim()) continue;
        const event = JSON.parse(line);
        if (event.stage === "error") throw new Error(event.message);
        onEvent(event);
        if (event.stage === "finished") completed = true;
      }
    }
    if (!completed)
      throw new Error(
        "The ingestion stream ended early. Run the batch again to recover its receipt.",
      );
  } finally {
    reader.releaseLock();
  }
}

function BatchPanel({
  fixtures,
  fixtureKey,
  onSelect,
  onIngest,
  receipt,
  error,
  busy,
  connected,
}) {
  const fixture = fixtures.find((item) => item.key === fixtureKey);
  const batch = fixture?.batch;
  const providers = [
    ...new Set(batch?.observations.map((item) => item.provider_id) ?? []),
  ];
  const inserted = receipt?.counts.inserted_observations;
  const created = receipt?.counts.created_entities;
  return (
    <section className="card work-card" aria-labelledby="batch-title">
      <div className="section-title">
        <span className="section-icon">
          <FileJson size={18} />
        </span>
        <div>
          <h2 id="batch-title">Synthetic batch</h2>
          <p>
            Choose a fixture series and run its batches in order on a fresh demo
            database.
          </p>
        </div>
      </div>
      <label htmlFor="fixture">Batch fixture</label>
      <div className="select-wrap">
        <select
          id="fixture"
          value={fixtureKey}
          onChange={(event) => onSelect(event.target.value)}
          disabled={!connected || Boolean(busy)}
        >
          {!fixtures.length && (
            <option value="">
              {busy === "startup"
                ? "Loading fixtures…"
                : "Fixtures unavailable"}
            </option>
          )}
          {[...new Set(fixtures.map((item) => item.group))].map((group) => (
            <optgroup key={group} label={group}>
              {fixtures
                .filter((item) => item.group === group)
                .map((item) => (
                  <option key={item.key} value={item.key}>
                    {item.label}
                  </option>
                ))}
            </optgroup>
          ))}
        </select>
        <ChevronDown size={16} aria-hidden="true" />
      </div>
      <div className="fixture-meta">
        {batch && (
          <>
            <span>
              {batch.observations.length}{" "}
              {batch.observations.length === 1 ? "observation" : "observations"}
            </span>
            <code>{providers.join(" · ")}</code>
          </>
        )}
      </div>
      <button
        className="button primary ingest"
        disabled={!batch || Boolean(busy)}
        onClick={onIngest}
      >
        <ArrowDownToLine size={16} />
        {busy === "ingest" ? "Ingesting batch…" : "Load & ingest"}
      </button>
      {batch && (
        <details className="data-details">
          <summary>View batch JSON</summary>
          <pre>{JSON.stringify(batch, null, 2)}</pre>
        </details>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {receipt?.status === "committed" && (
        <div className="receipt" role="status">
          {receipt.idempotent_replay ? (
            <ArrowRightLeft size={17} />
          ) : (
            <Check size={17} />
          )}
          <div>
            <strong>
              {receipt.idempotent_replay
                ? "Existing batch replayed"
                : "Batch committed"}
            </strong>
            <p>
              {receipt.idempotent_replay
                ? "WP6 returned the original receipt. Row counts stayed the same."
                : `${inserted} ${inserted === 1 ? "observation" : "observations"} inserted · ${created} ${created === 1 ? "POI" : "POIs"} created`}
            </p>
            {!receipt.idempotent_replay && (
              <p>
                {receipt.counts.linked_to_existing} linked to existing ·{" "}
                {receipt.counts.ambiguous} ambiguous
              </p>
            )}
          </div>
        </div>
      )}
      {receipt && (
        <details className="data-details">
          <summary>View ingest receipt</summary>
          <pre>{JSON.stringify(receipt, null, 2)}</pre>
        </details>
      )}
    </section>
  );
}

function StoragePanel({ counts, database, schemaVersion }) {
  const max = Math.max(1, ...Object.values(counts ?? {}));
  return (
    <section className="card work-card" aria-labelledby="storage-title">
      <div className="section-title">
        <span className="section-icon storage-icon">
          <Database size={18} />
        </span>
        <div>
          <h2 id="storage-title">SQLite storage</h2>
          <p>
            {schemaVersion
              ? `Schema v${schemaVersion} · All seven tables`
              : "Current row counts in the demo database."}
          </p>
        </div>
      </div>
      <ul className="counts" aria-live="polite">
        {tablePreviews.map(({ name, label, Icon }) => (
          <li key={name}>
            <div className="count-line">
              <Icon size={16} />
              <span>{label}</span>
              <code>{name}</code>
              <strong>{counts?.[name] ?? "—"}</strong>
            </div>
            <div className="track" aria-hidden="true">
              <span
                style={{ width: `${((counts?.[name] ?? 0) / max) * 100}%` }}
              />
            </div>
          </li>
        ))}
      </ul>
      {counts && (
        <div className="chart-scale">
          <span>0</span>
          <span>{max} rows</span>
        </div>
      )}
      {database && (
        <p className="db-path">
          <code>{database}</code>
        </p>
      )}
    </section>
  );
}

function SQLiteTables({ connected, ingesting }) {
  const [active, setActive] = useState(tablePreviews[0]);
  const [snapshot, setSnapshot] = useState(null);
  const [error, setError] = useState("");
  const name = active.name;

  useEffect(() => {
    if (!connected || ingesting) {
      setSnapshot(null);
      return;
    }
    const controller = new AbortController();
    setError("");
    setSnapshot(null);
    api("table", { name }, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setSnapshot({ name, ...data });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setError(error.message);
      });
    return () => controller.abort();
  }, [connected, ingesting, name]);

  const table = snapshot?.name === name ? snapshot : null;
  return (
    <section className="card work-card" aria-labelledby="sqlite-tables-title">
      <div className="section-title">
        <span className="section-icon storage-icon">
          <Table2 size={18} />
        </span>
        <div>
          <h2 id="sqlite-tables-title">SQLite tables</h2>
          <p>Read-only previews of up to 10 rows per table.</p>
        </div>
      </div>
      <div
        className="table-switcher"
        role="group"
        aria-label="Choose a SQLite table"
      >
        {tablePreviews.map((preview) => (
          <button
            className="button table-toggle"
            key={preview.name}
            type="button"
            aria-pressed={preview.name === name}
            disabled={!connected || ingesting}
            onClick={() => {
              if (preview.name === name) return;
              setError("");
              setActive(preview);
            }}
          >
            {preview.label}
          </button>
        ))}
      </div>
      <div className="table-preview-meta">
        <div>
          <code>{name}</code>
          <p>{active.hint}</p>
        </div>
        {table && (
          <span role="status">
            {table.rows.length} of {table.total} rows · Selected columns
          </span>
        )}
      </div>
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      {table ? (
        <div
          className="table-scroll"
          tabIndex={0}
          role="region"
          aria-label={active.label + " table preview"}
        >
          <table aria-label={name}>
            <thead>
              <tr>
                {table.columns.map((column) => (
                  <th scope="col" key={column}>
                    <code>{column}</code>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {table.rows.map((row) => (
                <tr key={JSON.stringify(active.keys.map((key) => row[key]))}>
                  {table.columns.map((column) => (
                    <td key={column}>
                      {row[column] === null ? (
                        <span className="sql-null">NULL</span>
                      ) : column === "status" &&
                        row[column] === "unresolved" ? (
                        <span className="unresolved-value">unresolved</span>
                      ) : column.endsWith("_id") || column === "decision" ? (
                        <code>{row[column]}</code>
                      ) : (
                        row[column]
                      )}
                    </td>
                  ))}
                </tr>
              ))}
              {!table.rows.length && (
                <tr>
                  <td className="table-empty" colSpan={table.columns.length}>
                    No rows in this table.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      ) : (
        !error && (
          <p className="table-empty" role="status">
            {!connected
              ? "Waiting for the demo database."
              : ingesting
                ? "Waiting for ingestion to finish."
                : "Loading table…"}
          </p>
        )
      )}
    </section>
  );
}

function App() {
  const [demo, setDemo] = useState(null);
  const [fixtureKey, setFixtureKey] = useState("");
  const [counts, setCounts] = useState(null);
  const [receipt, setReceipt] = useState(null);
  const [events, setEvents] = useState([]);
  const [tracedBatch, setTracedBatch] = useState(null);
  const [runNumber, setRunNumber] = useState(0);
  const [busy, setBusy] = useState("startup");
  const [batchError, setBatchError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    async function loadDemo() {
      try {
        const state = await api("state", {}, options);
        setDemo(state);
        setFixtureKey(state.fixtures[0]?.key ?? "");
        setCounts(state.counts);
      } catch (error) {
        if (!controller.signal.aborted) setBatchError(error.message);
      } finally {
        if (!controller.signal.aborted) setBusy("");
      }
    }
    loadDemo();
    return () => controller.abort();
  }, []);

  async function ingest() {
    setBusy("ingest");
    setBatchError("");
    setReceipt(null);
    setEvents([]);
    setRunNumber((number) => number + 1);
    setTracedBatch(
      demo.fixtures.find((fixture) => fixture.key === fixtureKey).batch,
    );
    try {
      await streamIngest(fixtureKey, (event) => {
        setEvents((current) => [...current, event]);
        if (event.receipt) {
          setReceipt(event.receipt);
          if (event.receipt.status !== "committed") {
            setBatchError(
              event.receipt.errors[0]?.message || "The batch did not commit.",
            );
          }
        }
        if (event.counts) setCounts(event.counts);
        if (event.storageError) setBatchError(event.storageError);
      });
    } catch (error) {
      setBatchError(error.message);
    } finally {
      setBusy("");
    }
  }

  return (
    <>
      <header className="topbar">
        <div className="page topbar-inner">
          <div className="brand">
            <span className="brand-mark">
              <MapPin size={20} />
            </span>
            WP6 <span className="brand-divider" /> POI Memory
          </div>
          <span className="status">
            <i className={demo ? "online" : ""} />
            {demo
              ? "Staged resolver · Local demo"
              : busy
                ? "Connecting to WP6…"
                : "WP6 unavailable"}
          </span>
        </div>
      </header>
      <main className="page">
        <div className="intro">
          <div>
            <h1>POI Memory Demo</h1>
            <p>
              Follow a synthetic provider batch from ingestion to canonical
              places.
            </p>
          </div>
          {demo && (
            <p className="clock">
              <span>Fixture clock</span>
              <time dateTime={demo.asOf}>
                {new Intl.DateTimeFormat("en-GB", {
                  dateStyle: "medium",
                  timeStyle: "short",
                  timeZone: "UTC",
                }).format(new Date(demo.asOf))}{" "}
                UTC
              </time>
            </p>
          )}
        </div>
        <div className="work-grid">
          <BatchPanel
            fixtures={demo?.fixtures ?? []}
            fixtureKey={fixtureKey}
            onSelect={(key) => {
              setFixtureKey(key);
              setReceipt(null);
              setTracedBatch(null);
              setEvents([]);
              setBatchError("");
            }}
            onIngest={ingest}
            receipt={receipt}
            error={batchError}
            busy={busy}
            connected={Boolean(demo)}
          />
          <StoragePanel
            counts={counts}
            database={demo?.database}
            schemaVersion={demo?.schemaVersion}
          />
        </div>
        <IngestionTrace
          key={runNumber + ":" + fixtureKey}
          observations={tracedBatch?.observations ?? []}
          events={events}
          running={busy === "ingest"}
          interrupted={Boolean(batchError)}
        />
        <SQLiteTables connected={Boolean(demo)} ingesting={busy === "ingest"} />
      </main>
    </>
  );
}

createRoot(document.getElementById("root")).render(<App />);
