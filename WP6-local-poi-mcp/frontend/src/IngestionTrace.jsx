import React, { useEffect, useState } from "react";
import {
  ArrowRight,
  Database,
  FileJson,
  GitMerge,
  MapPin,
  Play,
  Square,
} from "lucide-react";

// Only milestones the demo can actually observe at the current public interfaces.
const milestones = [
  ["received", "Batch Loading"],
  ["resolving", "Validation & DB Setup"],
  ["resolved", "Resolution & Planning"],
  ["receipt", "Resolver Plan Validation & DB Storage"],
  ["finished", "SQLite Read-back"],
];

const decisionLabels = {
  new_entity: "Create POI",
  exact_provider_id: "Exact provider match",
  match: "Match existing POI",
  ambiguous: "Ambiguous · keep separate",
  rejected: "Rejected observation",
};

function groupObservations(observations, assignments, stored, plan) {
  const byObservation = new Map(
    assignments.map((item) => [item.observation_id, item]),
  );
  const storedByObservation = new Map(
    stored.map((row) => [row.observation_id, row]),
  );
  const audits = new Map(
    (plan?.audits ?? []).map((item) => [item.observation_id, item]),
  );
  const newPlaces = new Map(
    (plan?.new_pois ?? []).map((item) => [item.poi_id, item]),
  );
  const groups = new Map();

  for (const observation of observations) {
    const decision = byObservation.get(observation.observation_id);
    // Names and addresses are NOT identity keys. Group only by the assigned POI.
    const key = decision?.poi_id
      ? "poi:" + decision.poi_id
      : "obs:" + observation.observation_id;
    if (!groups.has(key))
      groups.set(key, {
        key,
        poiId: decision?.poi_id,
        proposed: newPlaces.get(decision?.poi_id),
        records: [],
      });
    groups.get(key).records.push({
      observation,
      decision,
      audit: audits.get(observation.observation_id),
      stored: storedByObservation.get(observation.observation_id),
    });
  }
  return [...groups.values()];
}

function StageRail({ events, stageTimes, receipt, interrupted }) {
  const seen = Object.fromEntries(events.map((event) => [event.stage, event]));
  const replay = Boolean(receipt?.idempotent_replay);
  return (
    <ol className="stage-rail" aria-label="Backend milestones">
      {milestones.map(([stage, label]) => {
        const skipped =
          replay && (stage === "resolving" || stage === "resolved");
        const failed =
          (stage === "receipt" && receipt && receipt.status !== "committed") ||
          (stage === "finished" && seen.finished?.storageError);
        const stopped = Boolean(receipt && receipt.status !== "committed");
        const notReached = !seen[stage] && !skipped && (stopped || interrupted);
        let stageLabel = label;
        let stageNote = null;

        // Validation still happens on a replay, but there is no resolver-start
        // milestone to time it separately. The receipt interval includes it.
        if (stage === "resolving" && skipped) stageNote = "Included in replay";
        if (stage === "resolved" && skipped) {
          stageLabel = "Resolution skipped";
          stageNote = "Decisions reused";
        }
        if (stage === "receipt" && replay) stageLabel = "Validation & replay";
        if (stage === "receipt" && failed) stageLabel = "Batch stopped";
        if (stage === "finished" && failed)
          stageLabel = "Read-back unavailable";
        if (notReached) {
          stageNote =
            stage === "resolving" && stopped
              ? "Included in stop"
              : "Not completed";
        }
        return (
          <li
            key={stage}
            className={
              failed
                ? "stage-failed"
                : seen[stage]
                  ? "stage-done"
                  : skipped || notReached
                    ? "stage-skipped"
                    : ""
            }
          >
            <span className="stage-dot" aria-hidden="true" />
            <span>{stageLabel}</span>
            {Number.isFinite(stageTimes[stage]) && (
              <small>{stageTimes[stage].toFixed(2)} ms</small>
            )}
            {stageNote && <small>{stageNote}</small>}
          </li>
        );
      })}
    </ol>
  );
}

function StoredPOI({ group, receipt, finished, interrupted }) {
  const rows = group.records.map((record) => record.stored).filter(Boolean);
  const poi = rows.find((row) => row.poi_id);
  const sourceCount = new Set(
    rows
      .filter((row) => row.source_linked)
      .map((row) => JSON.stringify([row.provider_id, row.provider_record_id])),
  ).size;

  if (poi)
    return (
      <>
        <span className="trace-status">
          <Database size={13} />{" "}
          {receipt?.idempotent_replay
            ? "Already stored"
            : "Confirmed in SQLite"}
        </span>
        <strong>{poi.canonical_name}</strong>
        {poi.poi_status === "unresolved" && (
          <span className="unresolved-value">
            Unresolved POI · not automatically merged
          </span>
        )}
        {poi.canonical_address && <span>{poi.canonical_address}</span>}
        <code>{poi.poi_id}</code>
        {poi.possible_duplicate_of && (
          <span>
            Possible duplicate of <code>{poi.possible_duplicate_of}</code>
          </span>
        )}
        <span>
          {rows.length} batch{" "}
          {rows.length === 1 ? "observation" : "observations"} · {sourceCount}{" "}
          linked source {sourceCount === 1 ? "record" : "records"} in this batch
        </span>
      </>
    );
  if (receipt && receipt.status !== "committed")
    return <strong>Batch did not commit</strong>;
  if (finished?.storageError)
    return <strong>SQLite read-back unavailable</strong>;
  if (rows.length) return <strong>Observation stored without a POI</strong>;
  if (finished) return <strong>No corresponding row in SQLite</strong>;
  if (interrupted) return <strong>Storage could not be confirmed</strong>;
  return (
    <>
      <strong>
        {receipt
          ? "Checking SQLite…"
          : group.poiId
            ? "Proposed POI · awaiting commit"
            : "Awaiting resolution"}
      </strong>
      {group.proposed?.status === "unresolved" && (
        <span className="unresolved-value">Proposed unresolved POI</span>
      )}
      {group.poiId && <code>{group.poiId}</code>}
    </>
  );
}

function RecordGroup({ group, receipt, finished, interrupted }) {
  const unresolved =
    group.proposed?.status === "unresolved" ||
    group.records.some((record) => record.stored?.poi_status === "unresolved");
  return (
    <li
      className={"record-group" + (group.records.length > 1 ? " merged" : "")}
    >
      <ul className="record-paths">
        {group.records.map(({ observation, decision, audit, stored }) => {
          const rule = stored?.rule_id ?? audit?.rule_id;
          const reason = stored?.reason_code ?? audit?.reason_code;
          const decisionClass =
            {
              exact_provider_id: " exact-match",
              match: " cross-match",
              ambiguous: " ambiguous-match",
            }[decision?.decision] ?? "";
          return (
            <li className="record-path" key={observation.observation_id}>
              <div className="trace-node input-node">
                <strong>{observation.name}</strong>
                <span>
                  {observation.provider_id} / {observation.provider_record_id}
                </span>
                <code>{observation.observation_id}</code>
                {observation.address && <span>{observation.address}</span>}
              </div>
              <span className="path-arrow" aria-hidden="true">
                <ArrowRight size={15} />
              </span>
              <div className={"trace-node decision-node" + decisionClass}>
                <strong>
                  {decision
                    ? (decisionLabels[decision.decision] ?? decision.decision)
                    : receipt
                      ? "No assignment"
                      : "Pending decision"}
                </strong>
                {decision && <code>{decision.decision}</code>}
                {rule && (
                  <span>
                    <strong>{rule}</strong>
                    {reason ? " · " + reason : ""}
                  </span>
                )}
                {decision && receipt?.idempotent_replay && (
                  <span>From original receipt</span>
                )}
                {stored && (
                  <span className="stored-evidence">
                    Audit {stored.audit_saved ? "saved" : "not present"} · Index{" "}
                    {stored.index_saved ? "saved" : "not present"}
                  </span>
                )}
              </div>
            </li>
          );
        })}
      </ul>
      <span className="join-arrow" aria-hidden="true">
        <ArrowRight size={16} />
      </span>
      <div
        className={
          "trace-node output-node" + (unresolved ? " unresolved-node" : "")
        }
      >
        <StoredPOI
          group={group}
          receipt={receipt}
          finished={finished}
          interrupted={interrupted}
        />
      </div>
    </li>
  );
}

export default function IngestionTrace({
  observations,
  events,
  running,
  interrupted,
}) {
  const [playbackCount, setPlaybackCount] = useState(null);
  const playing = playbackCount !== null;
  const visibleEvents = playing ? events.slice(0, playbackCount) : events;

  // Each elapsedMs is cumulative from the start of the backend trace.
  // Subtract the previous observed milestone to obtain the stage duration.
  // Use the recorded timestamps, never the simulated playback delays.
  const timedEvents = visibleEvents.filter((event) =>
    Number.isFinite(event.elapsedMs),
  );
  const stageTimes = Object.fromEntries(
    timedEvents.map((event, index) => [
      event.stage,
      event.elapsedMs - (timedEvents[index - 1]?.elapsedMs ?? 0),
    ]),
  );
  const totalTime = Object.values(stageTimes).reduce(
    (sum, duration) => sum + duration,
    0,
  );

  const receipt = visibleEvents.find(
    (event) => event.stage === "receipt",
  )?.receipt;
  const plan = visibleEvents.find((event) => event.stage === "resolved")?.plan;
  const assignments =
    (receipt?.status === "committed"
      ? receipt.assignments
      : plan?.assignments) ?? [];
  const finished = visibleEvents.find((event) => event.stage === "finished");
  const groups = groupObservations(
    observations,
    assignments,
    finished?.stored ?? [],
    plan,
  );

  useEffect(() => {
    if (playbackCount === null) return;
    const timer = setTimeout(() => {
      setPlaybackCount(
        playbackCount + 1 < events.length ? playbackCount + 1 : null,
      );
    }, 650);
    return () => clearTimeout(timer);
  }, [playbackCount, events.length]);

  return (
    <section className="card trace-card" aria-labelledby="trace-title">
      <div className="trace-header">
        <div className="section-title">
          <span className="section-icon">
            <GitMerge size={18} />
          </span>
          <div>
            <h2 id="trace-title">Live ingestion trace</h2>
            <p>
              Follow each provider observation through the staged resolver to
              SQLite.
            </p>
          </div>
        </div>
        {(playing || finished) && (
          <button
            className="button secondary"
            onClick={() => setPlaybackCount(playing ? null : 1)}
          >
            {playing ? <Square size={14} /> : <Play size={14} />}
            {playing ? "Stop playback" : "Play recorded trace"}
          </button>
        )}
      </div>
      {groups.length ? (
        <>
          <StageRail
            events={visibleEvents}
            stageTimes={stageTimes}
            receipt={receipt}
            interrupted={!playing && interrupted}
          />
          {finished && Number.isFinite(finished.elapsedMs) && (
            <div
              className="trace-total"
              style={{
                display: "flex",
                justifyContent: "flex-end",
                gap: 6,
                margin: "-10px 0 18px",
                fontSize: 13,
                color: "var(--muted)",
              }}
              aria-live="polite"
            >
              Total time taken:
              <strong style={{ color: "var(--purple-dark)" }}>
                {totalTime.toFixed(2)} ms
              </strong>
            </div>
          )}
          <div className="trace-headings" aria-hidden="true">
            <span>
              <FileJson size={15} /> Incoming observations
            </span>
            <span>
              <GitMerge size={15} /> Resolver decisions
            </span>
            <span>
              <MapPin size={15} /> SQLite POIs
            </span>
          </div>
          <ul
            className="record-groups"
            aria-label="Observation paths to SQLite"
          >
            {groups.map((group) => (
              <RecordGroup
                key={group.key}
                group={group}
                receipt={receipt}
                finished={finished}
                interrupted={!playing && interrupted}
              />
            ))}
          </ul>
          {plan && (
            <details className="data-details">
              <summary>View resolver output (ResolutionPlan)</summary>
              <pre>{JSON.stringify(plan, null, 2)}</pre>
            </details>
          )}
          {receipt?.idempotent_replay && (
            <p className="replay-note">
              No new resolution plan or database writes were performed for this
              repeated batch.
            </p>
          )}
        </>
      ) : (
        <div className="empty">
          Choose a fixture and click <strong>Load &amp; ingest</strong> to see
          the live paths.
        </div>
      )}
      <span className="sr-only" aria-live="polite">
        {playing
          ? "Playing recorded backend events."
          : finished
            ? "Ingestion trace complete."
            : running
              ? "Waiting for WP6 ingestion events."
              : ""}
      </span>
    </section>
  );
}
