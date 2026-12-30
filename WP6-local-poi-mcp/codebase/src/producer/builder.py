"""Saved MetaRec tool outputs -> POIObservationBatchV1 batches (deliverable D1).

Reads capture folders that were saved earlier (it never calls a provider),
takes the first successful attempt of each search, groups the searches into one
batch per MetaRec request (same round and same search topic, for example Google
and Yelp for "chicken rice"), and maps every item with the tool's mapper.

Each capture folder holds a manifest.json listing its capture files; each
capture file holds one tool call: round, label, domain, tool, input, success,
output (the items), error, captured_at_end and source_commit.

Every batch gets its own batch ID, made from the time and a fingerprint of its
content (batch_name below): the same search on another day gets another ID, and
the same saved results always get the same one, so a replay is recognised.

Failed searches with no later success become provider_errors entries with a
safe code and a fixed sentence, never the raw error message.
"""

from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
import json
import re

from .mappers import BATCH_FIELDS, MAPPERS, NEVER_STORED, present, sha256, text_or_none
from .settings import ProducerSettings

SAFE_NAME = re.compile(r"[A-Za-z0-9_.:-]+")


class ProducerError(ValueError):
    pass


def safe_name(name, what: str) -> str:
    """Names taken from the capture files may only use letters, digits and
    - _ . : and never '..', so nothing can point outside its own folder."""
    if not isinstance(name, str) or not SAFE_NAME.fullmatch(name) or ".." in name:
        raise ProducerError(f"Stopped: unsafe {what} in the capture files: {name!r}")
    return name


def topic_of(label: str) -> str:
    """'gmap_hotels_example-town' and 'osm_hotels_example-town' -> 'hotels_example-town'."""
    topic = label.split("_", 1)[1]
    return topic[: -len("_again")] if topic.endswith("_again") else topic


def error_code(message: str) -> tuple[str, str]:
    text = (message or "").lower()
    if "timed out" in text or "timeout" in text:
        return "TIMEOUT", "The provider did not answer in time."
    if "502" in text:
        return "UPSTREAM_502", "The provider's server was at capacity (HTTP 502)."
    if "nonetype" in text or "expected array" in text:
        return "PROVIDER_ERROR", "The provider returned an error instead of results."
    return "TOOL_FAILED", "The tool call failed."


def batch_name(batch) -> str:
    """'20261218T010000Z-3f9c2a71b0de': when the results were captured, and a
    short fingerprint of the batch. No search words, because the batch ID is
    kept permanently. The names of the capture folders are left out of the
    fingerprint: the same results saved in another folder are the same batch."""
    captured = datetime.fromisoformat(batch["captured_at"].replace("Z", "+00:00")).astimezone(timezone.utc)
    ext = {k: v for k, v in batch["extensions"].items() if k != "capture_folders"}
    ext["source_runs"] = [{k: v for k, v in run.items() if k != "capture_folder"} for run in ext["source_runs"]]
    return f"{captured:%Y%m%dT%H%M%SZ}-{sha256({**batch, 'extensions': ext})[7:19]}"


def load_captures(captures: Path):
    """All capture records, oldest folder first: {(round, label): [records...]}."""
    attempts = defaultdict(list)
    for folder in sorted(p for p in Path(captures).iterdir() if (p / "manifest.json").is_file()):
        manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
        for entry in manifest["files"]:
            record = json.loads((folder / safe_name(entry.get("file"), "file name")).read_text(encoding="utf-8"))
            record["_folder"] = folder.name
            attempts[(record["round"], record["label"])].append(record)
    return attempts


class BatchBuilder:
    def __init__(self, settings: ProducerSettings | None = None, mappers=None):
        self.settings = settings or ProducerSettings()
        self.mappers = mappers or MAPPERS

    def observation(self, tool, rank, item, observed_at):
        mapper = self.mappers[tool]
        mapped, reason = mapper.map(item)
        if mapped is None:
            return None, reason
        fields, ext = mapped
        return {
            "observation_id": f"{tool}:{rank:02d}",
            "rank": rank,
            "provider_id": mapper.provider_id,
            "tool_name": tool,
            "observed_at": observed_at,
            **fields,
            "field_presence": [f for f in BATCH_FIELDS if present(fields.get(f))],
            "raw_payload_hash": sha256({"provider_id": mapper.provider_id, "item": {
                k: v for k, v in item.items() if k not in NEVER_STORED}}),
            "retention_class": mapper.retention_class,
            "expires_at": None,
            "extensions": ext,
        }, None

    def build(self, attempts):
        """Returns (batches, report)."""
        groups = defaultdict(list)
        for (rnd, label), records in attempts.items():
            groups[(rnd, records[0]["domain"], topic_of(label))].append((label, records))
        batches, report = [], {"skipped": [], "errors": [], "per_batch": []}
        for (rnd, domain, topic), members in sorted(groups.items()):
            observations, provider_errors, source_runs, folders = [], [], [], set()
            location_text, captured = None, []
            for label, records in sorted(members):
                success = next((r for r in records if r.get("success")), None)
                tool = records[0]["tool"]
                if tool not in self.mappers:
                    raise ProducerError(f"Stopped: no mapper for tool {tool!r}")
                provider = self.mappers[tool].provider_id
                for r in records:
                    location_text = location_text or text_or_none((r.get("input") or {}).get("location"))
                run = {"label": label, "tool_name": tool, "provider_id": provider,
                       "attempt_count": len(records)}
                if success is None:
                    last = records[-1]
                    code, detail = error_code(last.get("error") or "")
                    provider_errors.append({"provider_id": provider, "tool_name": tool, "code": code,
                                            "retryable": True, "occurred_at": last["captured_at_end"],
                                            "detail": detail})
                    run.update(outcome="failed", item_count=0, error_code=code)
                    report["errors"].append(f"r{rnd} {label}: {code} after {len(records)} attempt(s)")
                    source_runs.append(run)
                    continue
                folders.add(success["_folder"])
                captured.append(success["captured_at_end"])
                output = success.get("output") or []
                run.update(outcome="success" if output else "empty", item_count=len(output),
                           capture_folder=success["_folder"])
                source_runs.append(run)
                for rank, item in enumerate(output, 1):
                    obs, reason = self.observation(tool, rank, item, success["captured_at_end"])
                    if obs is None:
                        report["skipped"].append(f"r{rnd} {label} rank {rank}: {reason}")
                        continue
                    observations.append(obs)
            batch = {
                "schema_version": "poi-observation-batch/1.0",
                "captured_at": max(captured) if captured else max(
                    r["captured_at_end"] for _, rs in members for r in rs),
                "query_context": {"domain": domain, "language": self.settings.language,
                                  "location_text": location_text, "center": None, "radius_m": None},
                "observations": observations,
                "within_batch_links": [],
                "provider_errors": provider_errors,
                "extensions": {"producer": self.settings.version,
                               "source_commit": members[0][1][0].get("source_commit"),
                               "source_runs": source_runs,
                               "capture_folders": sorted(folders)},
            }
            if self.settings.country:
                batch["extensions"]["country"] = self.settings.country
            name = batch_name(batch)
            batch.update(batch_id=f"wp6-{name}", request_id=f"wp6-request-{name}")
            if self.settings.validate:
                from src.models.contracts import POIObservationBatchV1
                POIObservationBatchV1.model_validate_json(json.dumps(batch))   # raises on any mismatch
            batches.append(batch)
            report["per_batch"].append({"batch_id": batch["batch_id"], "round": rnd, "domain": domain,
                                        "searches": [run["label"] for run in source_runs],
                                        "observations": len(observations),
                                        "provider_errors": len(provider_errors)})
        return batches, summarise(batches, report)


def summarise(batches, report):
    by, ids = Counter(), defaultdict(list)
    for b in batches:
        for o in b["observations"]:
            by[(b["query_context"]["domain"], o["provider_id"])] += 1
            ids[(o["provider_id"], o["provider_record_id"])].append(b["batch_id"])
    report["observations_by_domain_provider"] = {f"{d} | {p}": n for (d, p), n in sorted(by.items())}
    report["observations_total"] = sum(by.values())
    report["unique_provider_records"] = len(ids)
    report["provider_records_in_more_than_one_batch"] = sum(len(v) > 1 for v in ids.values())
    report["same_record_twice_in_one_batch"] = sum(len(v) != len(set(v)) for v in ids.values())
    return report


def build_batch(tool_calls, settings: ProducerSettings | None = None):
    """The tool calls of ONE MetaRec request (records shaped like the capture
    files, attempts in order) -> (batch, report). A future MetaRec sink can call
    this directly instead of saving capture files first."""
    attempts = defaultdict(list)
    for call in tool_calls:
        call = dict(call)
        call.setdefault("_folder", "live")
        attempts[(call["round"], call["label"])].append(call)
    batches, report = BatchBuilder(settings).build(attempts)
    if len(batches) != 1:
        raise ProducerError(f"Stopped: these tool calls make {len(batches)} batches, not one request")
    return batches[0], report


def build_batches(captures: Path, settings: ProducerSettings | None = None):
    """Saved capture folders -> (batches, report)."""
    return BatchBuilder(settings).build(load_captures(captures))


def write_batches(batches, report, out: Path) -> None:
    """Writes batches/<batch_id>.json and producer_report.json into a new folder."""
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    (out / "batches").mkdir()
    for batch in batches:
        (out / "batches" / f"{batch['batch_id']}.json").write_text(
            json.dumps(batch, ensure_ascii=False, indent=1), encoding="utf-8")
    (out / "producer_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
