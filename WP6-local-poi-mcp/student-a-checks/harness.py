"""Checks harness: an in-memory stand-in for storage, and a batch runner.

Not part of the delivered code (codebase/AGENTS.md: checks are separate
scripts, never pytest files). Nothing here touches a database file or the
network. The staged resolver is used exactly as ingestion uses it
(resolve_detailed per batch); MemoryStore plays storage's part.

Run a folder of batches (invented or real) through the resolver:
  python student-a-checks/harness.py BATCH_FOLDER OUT_FOLDER --order ORDER.json [--runs main,x2]
"""

import argparse
import collections
import hashlib
import json
import sys
from pathlib import Path

CODEBASE = Path(__file__).resolve().parent.parent / "codebase"
if str(CODEBASE) not in sys.path:
    sys.path.insert(0, str(CODEBASE))

from src.resolution.staged.cleaning import clean_coordinates          # noqa: E402
from src.resolution.staged.decision import build_record                # noqa: E402
from src.resolution.staged.ids import RepeatableIds                    # noqa: E402
from src.resolution.staged.lookups import BundleIndex, ReturningListing, source_key_of  # noqa: E402
from src.resolution.staged.policy import MatchPolicy                   # noqa: E402
from src.resolution.staged.records import clean_observation            # noqa: E402
from src.resolution.staged.resolver import ResolutionError, StagedResolver  # noqa: E402
from src.resolution.staged.safeguards import SAME_NAME                 # noqa: E402
from src.resolution.staged.searches import CandidateFinder             # noqa: E402

MAIN = MatchPolicy.as_written()


def RunSettings(**changes):
    """A policy that differs from Part A as written by the named switches only."""
    return MatchPolicy.as_written(**changes)


# ------------------------------------------------------------------------------
# Storage's part, in memory
# ------------------------------------------------------------------------------

class MemoryStore(BundleIndex):
    """Places, listings, versions and seen-in rows, kept in memory."""

    def __init__(self, id_prefix="poi_"):
        super().__init__()
        self.seen_in = []
        self.id_prefix = id_prefix
        self._next = 1

    def new_place(self, record, created_by, status="normal", note=None, poi_id=None,
                  possible_duplicate_of=None, fallback_key=None):
        if poi_id is None:
            poi_id = f"{self.id_prefix}{self._next:04d}"
            self._next += 1
        return super().new_place(poi_id, record, created_by, status=status, note=note,
                                 possible_duplicate_of=possible_duplicate_of, fallback_key=fallback_key)

    def attach(self, record, poi_id, fallback_key=None):
        key = super().attach(record, poi_id, fallback_key)
        self._seen(record, key, poi_id)
        return key

    def reuse(self, record, key):
        """The same listing came back: keep the place; new version if changed,
        unless the record is older than what is stored."""
        source = self.sources[key]
        back = ReturningListing(source["versions"][-1], record, key)
        if back.replaced:
            source["versions"].append(back.current)
        else:
            source["versions"][-1] = back.current
        self.places[source["poi_id"]]["domains"].add(record["domain"])
        self._seen(record, key, source["poi_id"])
        return back.flags

    def _seen(self, record, key, poi_id):
        self.seen_in.append({"ref": record["ref"], "rank": record["rank"],
                             "observed_at": record["observed_at"], "source_key": key, "poi_id": poi_id})

    def current_bundles(self, poi_id):
        return self.place_bundles(poi_id)

    def r1_lookup(self, record):
        if record["provider_record_id"] is None:
            return None
        key = source_key_of(record)
        owners = self.claims.get(key, set())
        if len(owners) > 1:
            return ("R0", sorted(owners), key)
        if len(owners) == 1:
            return ("R1", next(iter(owners)), key)
        return None

    def search(self, record, policy):
        return CandidateFinder(policy).find(record, self)

    def commit(self, overlay):
        """Write what one batch did, in order (storage's part, Part A 11.2)."""
        for op in overlay.operations:
            if op[0] == "new_place":
                _, poi_id, record, created_by, status, unsure_of, fkey = op
                self.new_place(record, created_by, status=status, poi_id=poi_id,
                               possible_duplicate_of=unsure_of, fallback_key=fkey)
            elif op[0] == "attach":
                _, poi_id, record, fkey = op
                self.attach(record, poi_id, fkey)
            else:
                _, poi_id, record, key, _flags = op
                self.reuse(record, key)


# ------------------------------------------------------------------------------
# One record at a time, straight on a store (used by the rule checks)
# ------------------------------------------------------------------------------

def decide(incoming, store, policy):
    return StagedResolver(policy).decide(incoming, store)


def apply(store, incoming, result, record):
    """What the answer does to the store (Part A 11.2), for single-record checks."""
    rule = result["rule"]
    if rule in ("R1", "R2"):
        record["drift_flags"] = store.reuse(incoming, result["key"])
        poi, created = result["poi_id"], False
    elif rule == "R5":
        poi, created = result["boxes"]["PASSES"][0], False
        store.attach(incoming, poi)
    elif record["outcome"] == "NEW":
        poi, created = store.new_place(incoming, rule), True
    else:
        poi, created = store.new_place(incoming, rule, status="unresolved"), True
        if rule == "R8":
            store.places[poi]["possible_duplicate_of"] = result["boxes"]["STILL_POSSIBLE"][0]
    return {"observation_ref": incoming["ref"], "assigned_poi_id": poi,
            "created": created, "status": store.places[poi]["status"]}


# ------------------------------------------------------------------------------
# Whole batches, as ingestion runs them
# ------------------------------------------------------------------------------

DOMAINS = {"restaurant", "hotel", "attraction"}


class BatchRejected(Exception):
    def __init__(self, code, detail):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


def _hash(batch):
    return hashlib.sha256(json.dumps(batch, sort_keys=True, ensure_ascii=False,
                                     separators=(",", ":")).encode()).hexdigest()


def input_checks(batch, seen_hashes):
    """Part A 5.2, in order (ingestion's part). Returns "replay" for an exact
    replay; raises BatchRejected for anything that must stop the batch."""
    domain = batch.get("query_context", {}).get("domain")
    if domain not in DOMAINS:
        raise BatchRejected("INVALID_DOMAIN", str(domain))
    for o in batch.get("observations", []):
        if not (o.get("name") or "").strip():
            raise BatchRejected("EMPTY_NAME", o.get("observation_id"))
        if o.get("provider_id") == "local-poi-mcp" or str(o.get("tool_name", "")).startswith("local."):
            raise BatchRejected("SELF_INGEST_FORBIDDEN", o.get("observation_id"))
        if any(x in (str(o.get("provider_id", "")) + str(o.get("tool_name", ""))).lower()
               for x in ("xhs", "xiaohongshu")):
            raise BatchRejected("XHS_NOT_INGESTED", o.get("observation_id"))
    h = _hash(batch)
    if batch["batch_id"] in seen_hashes:
        if seen_hashes[batch["batch_id"]] == h:
            return "replay"
        raise BatchRejected("BATCH_ID_REUSED_WITH_DIFFERENT_CONTENT", batch["batch_id"])
    for o in batch.get("observations", []):
        if clean_coordinates(o.get("coordinates"))[1]:
            raise BatchRejected("INVALID_COORDINATES", o.get("observation_id"))
        t = str(o.get("observed_at", ""))
        if not (t.endswith("Z") or t.endswith("+00:00")):
            raise BatchRejected("TIME_NOT_UTC", o.get("observation_id"))
    seen_hashes[batch["batch_id"]] = h
    return None


def run(batches, policy, id_prefix="pilot_poi_"):
    """Every batch through the staged resolver, then into the memory store."""
    store, seen_hashes = MemoryStore(id_prefix), {}
    resolver = StagedResolver(policy, ids=RepeatableIds(prefix=id_prefix))
    decisions, commits, notes, failures = [], [], [], []
    provider_errors = 0
    for batch in batches:
        try:
            if input_checks(batch, seen_hashes) == "replay":
                failures.append({"batch_id": batch["batch_id"], "result": "REPLAY_NO_WRITES"})
                continue
        except BatchRejected as e:
            failures.append({"batch_id": batch["batch_id"], "result": "REJECTED", "code": e.code})
            continue
        provider_errors += len(batch.get("provider_errors") or [])
        batch_notes = []
        try:
            resolution = resolver.resolve_detailed(
                batch, store, observe=lambda inc, res, rec, view: batch_notes.append(_note(inc, res, rec, view)))
        except ResolutionError as e:
            failures.append({"batch_id": batch["batch_id"], "result": "ROLLED_BACK", "code": e.code})
            continue                                   # nothing from this batch is kept
        store.commit(resolution.overlay)
        for o, note in zip(resolution.outcomes, batch_notes):
            decisions.append(o.record)
            commits.append({k: o.commit[k] for k in ("observation_ref", "assigned_poi_id", "created", "status")})
            notes.append(note)
    return store, decisions, commits, notes, failures, provider_errors


# ------------------------------------------------------------------------------
# Labels for counting only (not rules; nothing is switched on)
# ------------------------------------------------------------------------------

def why_p0_missed(result):
    """For an AMBIGUOUS answer from R6/R7/R8, which strict-rule parts failed on
    the still-possible (or rival) candidates' best bundle."""
    rule = result["rule"]
    if rule == "R3":
        return "CUT_OFF"
    if rule == "R7":
        return "MAJOR_CONFLICT"
    if rule not in ("R6", "R8"):
        return None
    labels = set()
    for poi_id, i in result["entries"].items():
        if i["box"] not in ("STILL_POSSIBLE", "RIVAL"):
            continue
        best = min(i["bundles"], key=lambda b: len(b["p0_failed"]))
        labels.add(_label(best))
    if rule == "R6":
        return "SEVERAL_PLAUSIBLE:" + "+".join(sorted(labels))
    return labels.pop()


def _label(b):
    ev, failed = b["evidence"], set(b["p0_failed"])
    name_ok = ev["name"] in SAME_NAME
    if failed == {"name"}:
        return "FUZZY_NAME_TYPE" + ("(containment)" if "NAME_CONTAINMENT" in b["flags"] else "")
    if failed == {"safeguards"}:
        return "UNIT_OR_BUILDING_UNRESOLVED"
    if name_ok and ev["address"] == "MISSING" and ev["spatial"] == "MISSING":
        exact_contact = ev["phone"] == "EXACT" or ev["website"] == "EXACT_URL"
        return "NO_LOCATION_EVIDENCE" + ("(phone/website EXACT: P3/T2-type)" if exact_contact else "")
    if name_ok and failed == {"distance"} and ev["spatial"] == "MISSING":
        return "P2_TYPE(address only)"
    if name_ok and failed == {"address"} and ev["address"] == "MISSING":
        return "P2_TYPE(point only)"
    if name_ok and failed == {"distance"} and ev["spatial"] == "INTERMEDIATE":
        return "INTERMEDIATE_DISTANCE" + ("(both large-place labels: T4-type)" if b["both_large_place"] else "")
    return "OTHER:" + "+".join(sorted(failed))


def report_tags(result, record):
    """Groups Part A says to report separately."""
    tags = []
    if record["rule_id"] == "R5":
        win = [b for b in result["entries"][record["selected_poi_id"]]["bundles"] if b["p0_ok"]]
        if any(b["evidence"]["unit"] == "MISSING_BOTH" and not b["unit_required"] for b in win):
            tags.append("UNKNOWN_UNIT_MATCH")
        if result.get("past_possible_duplicate"):
            tags.append("MATCH_PAST_POSSIBLE_DUPLICATE")
    tags += record["flags"]
    return tags


def _note(inc, result, rec, view):
    """Facts for counting, taken before the record's answer is applied."""
    note = {"ref": inc["ref"], "domain": inc["domain"], "provider_id": inc["provider_id"],
            "rule": rec["rule_id"], "outcome": rec["outcome"],
            "why_p0_missed": why_p0_missed(result) if rec["outcome"] == "AMBIGUOUS" else None,
            "tags": report_tags(result, rec) if result["rule"] not in ("R1", "R2") else [],
            "cross_domain_candidates": [], "cross_domain_match": False,
            "returning_unresolved": False, "shared_phone_pairs": 0,
            "containment_strict": None}
    if result["rule"] in ("R1", "R2"):
        note["returning_unresolved"] = view.place(result["poi_id"])["status"] == "unresolved"
        return note
    for poi, i in result.get("entries", {}).items():
        doms = view.place(poi)["domains"]
        if inc["domain"] not in doms and i["box"] != "RULED_OUT":
            note["cross_domain_candidates"].append(i["box"])
        for b in i["bundles"]:
            if b["evidence"]["phone"] == "EXACT" and b["evidence"]["name"] == "DIFFERENT":
                note["shared_phone_pairs"] += 1
            if "NAME_CONTAINMENT" in b["flags"]:
                note["containment_strict"] = bool(b["name_containment_strict_block"])
    if rec["rule_id"] == "R5":
        note["cross_domain_match"] = inc["domain"] not in view.place(rec["selected_poi_id"])["domains"]
    return note


def counts(store, notes, failures, provider_errors):
    c = {"records": len(notes), "batch_failures": failures, "provider_error_entries": provider_errors}
    by = lambda f: dict(sorted(collections.Counter(f(n) for n in notes).items()))   # noqa: E731
    c["outcome_by_domain"] = by(lambda n: f"{n['domain']}|{n['outcome']}")
    c["rule_by_domain"] = by(lambda n: f"{n['domain']}|{n['rule']}")
    c["outcome_by_provider"] = by(lambda n: f"{n['provider_id']}|{n['outcome']}")
    c["why_p0_missed"] = by(lambda n: f"{n['domain']}|{n['why_p0_missed']}") if notes else {}
    c["why_p0_missed"] = {k: v for k, v in c["why_p0_missed"].items() if not k.endswith("|None")}
    c["report_groups"] = dict(collections.Counter(t for n in notes for t in n["tags"]))
    c["name_containment_records"] = {
        "any_order": sum(1 for n in notes if n["containment_strict"] is not None),
        "also_one_unbroken_block": sum(1 for n in notes if n["containment_strict"])}
    c["cross_domain"] = {
        "records_with_cross_domain_candidate_in_play": sum(1 for n in notes if n["cross_domain_candidates"]),
        "boxes": dict(collections.Counter(b for n in notes for b in n["cross_domain_candidates"])),
        "cross_domain_matches": sum(1 for n in notes if n["cross_domain_match"])}
    c["returning_records_on_unresolved_places"] = sum(1 for n in notes if n["returning_unresolved"])
    c["shared_phone_pairs_with_different_names"] = sum(n["shared_phone_pairs"] for n in notes)
    c["store"] = {"places": len(store.places),
                  "unresolved_places": sum(1 for p in store.places.values() if p["status"] == "unresolved"),
                  "places_with_2plus_sources": sum(1 for p in store.places.values() if len(p["source_keys"]) > 1),
                  "sources": len(store.sources), "seen_in": len(store.seen_in)}
    return c


# ------------------------------------------------------------------------------
# Command line
# ------------------------------------------------------------------------------

RUNS = {
    "main": RunSettings(name="main"),
    "x2": RunSettings(name="x2_same_address", x2_same_address=True),
    "default": MatchPolicy(),
}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Run batches through the staged resolver (in memory).")
    ap.add_argument("batches")
    ap.add_argument("out")
    ap.add_argument("--order", required=True, help="JSON list of batch_ids in the order to process")
    ap.add_argument("--runs", default="default")
    args = ap.parse_args(argv)
    batches = [json.load(open(p, encoding="utf-8")) for p in sorted(Path(args.batches).glob("*.json"))]
    order = json.load(open(args.order, encoding="utf-8"))
    by_id = {b["batch_id"]: b for b in batches}
    if sorted(order) != sorted(by_id) or len(order) != len(set(order)):
        raise SystemExit("the order file must list every batch_id exactly once")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=False)
    for key in args.runs.split(","):
        policy = RUNS[key]
        store, decisions, commits, notes, failures, perr = run([by_id[i] for i in order], policy)
        d = out / key
        d.mkdir()
        with open(d / "decisions.jsonl", "w", encoding="utf-8") as f:
            for r in decisions:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        with open(d / "commits.jsonl", "w", encoding="utf-8") as f:
            for r in commits:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        (d / "counts.json").write_text(json.dumps(counts(store, notes, failures, perr), indent=2,
                                                  ensure_ascii=False))
        print(f"run {key}: {len(decisions)} records, failures {len(failures)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
