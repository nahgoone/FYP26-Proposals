import React, { useEffect, useState } from 'react'
import { ArrowRight, Database, FileJson, GitMerge, MapPin, Play, Square } from 'lucide-react'

const milestones = [
  ['received', 'Batch received'],
  ['validated', 'Batch validated'],
  ['resolved', 'POIs resolved'],
  ['writing', 'SQLite write started'],
  ['receipt', 'SQLite commit'],
]

const decisionLabels = {
  new_entity: 'Create POI',
  exact_provider_id: 'Exact provider match',
  ambiguous: 'Ambiguous match',
  rejected: 'Rejected observation',
}

function groupObservations(observations, assignments, stored) {
  const byObservation = new Map(assignments.map(item => [item.observation_id, item]))
  const storedByObservation = new Map(stored.map(row => [row.observation_id, row]))
  const groups = new Map()

  for (const observation of observations) {
    const decision = byObservation.get(observation.observation_id)
    const key = decision?.poi_id ?? observation.observation_id
    if (!groups.has(key)) groups.set(key, { key, poiId: decision?.poi_id, records: [] })
    groups.get(key).records.push({
      observation,
      decision,
      stored: storedByObservation.get(observation.observation_id),
    })
  }
  return [...groups.values()]
}

function StageRail({ events, receipt }) {
  const seen = Object.fromEntries(events.map(event => [event.stage, event]))
  const replay = Boolean(receipt?.idempotent_replay || seen.replaying)
  return (
    <ol className="stage-rail" aria-label="Backend milestones">
      {milestones.map(([stage, label]) => {
        const skipped = replay && (stage === 'resolved' || stage === 'writing')
        const failed = stage === 'receipt' && receipt && receipt.status !== 'committed'
        let stageLabel = label
        if (stage === 'resolved' && skipped) stageLabel = 'Original decisions reused'
        if (stage === 'writing' && skipped) stageLabel = 'Write skipped'
        if (stage === 'receipt' && replay) stageLabel = 'Receipt replayed'
        if (failed) stageLabel = 'Batch stopped'
        return (
          <li key={stage} className={failed ? 'stage-failed' : seen[stage] ? 'stage-done' : skipped ? 'stage-skipped' : ''}>
            <span className="stage-dot" aria-hidden="true" />
            <span>{stageLabel}</span>
            {seen[stage] && <small>+{seen[stage].elapsedMs} ms</small>}
          </li>
        )
      })}
    </ol>
  )
}

function StoredPOI({ group, receipt, finished, interrupted }) {
  const rows = group.records.map(record => record.stored).filter(Boolean)
  const poi = rows.find(row => row.poi_id)
  const sourceCount = new Set(
    rows.filter(row => row.source_linked).map(row => JSON.stringify([row.provider_id, row.provider_record_id])),
  ).size

  if (poi) return (
    <>
      <span className="trace-status"><Database size={13} /> {receipt?.idempotent_replay ? 'Already stored' : 'Confirmed in SQLite'}</span>
      <strong>{poi.canonical_name}</strong>
      {poi.canonical_address && <span>{poi.canonical_address}</span>}
      <code>{poi.poi_id}</code>
      <span>{rows.length} batch {rows.length === 1 ? 'observation' : 'observations'} · {sourceCount} source {sourceCount === 1 ? 'record' : 'records'}</span>
    </>
  )
  if (receipt && receipt.status !== 'committed') return <strong>Batch did not commit</strong>
  if (finished?.storageError) return <strong>SQLite read-back unavailable</strong>
  if (rows.length) return <strong>Observation stored without a POI</strong>
  if (finished) return <strong>No corresponding row in SQLite</strong>
  if (interrupted) return <strong>Storage could not be confirmed</strong>
  return (
    <>
      <strong>{receipt ? 'Checking SQLite…' : group.poiId ? 'Awaiting commit' : 'Awaiting resolution'}</strong>
      {group.poiId && <code>{group.poiId}</code>}
    </>
  )
}

function RecordGroup({ group, receipt, finished, interrupted }) {
  return (
    <li className={'record-group' + (group.records.length > 1 ? ' merged' : '')}>
      <ul className="record-paths">
        {group.records.map(({ observation, decision }) => (
          <li className="record-path" key={observation.observation_id}>
            <div className="trace-node input-node">
              <strong>{observation.name}</strong>
              <span>{observation.provider_id} / {observation.provider_record_id}</span>
              <code>{observation.observation_id}</code>
              {observation.address && <span>{observation.address}</span>}
            </div>
            <span className="path-arrow" aria-hidden="true"><ArrowRight size={15} /></span>
            <div className={'trace-node decision-node' + (decision?.decision === 'exact_provider_id' ? ' exact-match' : '')}>
              <strong>{decision ? (decisionLabels[decision.decision] ?? decision.decision) : receipt ? 'No assignment' : 'Pending decision'}</strong>
              {decision && <code>{decision.decision}</code>}
              {decision && receipt?.idempotent_replay && <span>From original receipt</span>}
            </div>
          </li>
        ))}
      </ul>
      <span className="join-arrow" aria-hidden="true"><ArrowRight size={16} /></span>
      <div className="trace-node output-node">
        <StoredPOI group={group} receipt={receipt} finished={finished} interrupted={interrupted} />
      </div>
    </li>
  )
}

export default function IngestionTrace({ observations, events, running, interrupted }) {
  const [playbackCount, setPlaybackCount] = useState(null)
  const playing = playbackCount !== null
  const visibleEvents = playing ? events.slice(0, playbackCount) : events
  const receipt = visibleEvents.find(event => event.stage === 'receipt')?.receipt
  const resolved = visibleEvents.find(event => event.stage === 'resolved')
  const assignments = (receipt?.status === 'committed' ? receipt.assignments : resolved?.assignments) ?? []
  const finished = visibleEvents.find(event => event.stage === 'finished')
  const groups = groupObservations(observations, assignments, finished?.stored ?? [])

  useEffect(() => {
    if (playbackCount === null) return
    const timer = setTimeout(() => {
      setPlaybackCount(playbackCount + 1 < events.length ? playbackCount + 1 : null)
    }, 650)
    return () => clearTimeout(timer)
  }, [playbackCount, events.length])

  return (
    <section className="card trace-card" aria-labelledby="trace-title">
      <div className="trace-header">
        <div className="section-title">
          <span className="section-icon"><GitMerge size={18} /></span>
          <div><h2 id="trace-title">Live ingestion trace</h2><p>Follow each observation to the POI assigned by WP6.</p></div>
        </div>
        {(playing || finished) && (
          <button className="button secondary" onClick={() => setPlaybackCount(playing ? null : 1)}>
            {playing ? <Square size={14} /> : <Play size={14} />}
            {playing ? 'Stop playback' : 'Play recorded trace'}
          </button>
        )}
      </div>
      {groups.length ? (
        <>
          <StageRail events={visibleEvents} receipt={receipt} />
          <div className="trace-headings" aria-hidden="true">
            <span><FileJson size={15} /> Incoming observations</span>
            <span><GitMerge size={15} /> WP6 decisions</span>
            <span><MapPin size={15} /> SQLite POIs</span>
          </div>
          <ul className="record-groups" aria-label="Observation paths to SQLite">
            {groups.map(group => (
              <RecordGroup key={group.key} group={group} receipt={receipt} finished={finished}
                interrupted={!playing && interrupted} />
            ))}
          </ul>
        </>
      ) : (
        <div className="empty">Choose a fixture and click <strong>Load &amp; ingest</strong> to see the live paths.</div>
      )}
      <span className="sr-only" aria-live="polite">
        {playing ? 'Playing recorded backend events.' : finished ? 'Ingestion trace complete.'
          : running ? 'Waiting for WP6 ingestion events.' : ''}
      </span>
    </section>
  )
}
