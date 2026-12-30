"""The staged resolver: Match Guide Part A, steps 1 to 7, through the shared
Resolver interface (resolve(batch, view) -> ResolutionPlan).

For each record, in batch order (Part A 1.5):
  clean the fields -> is this listing already known? (R0, R1, R2)
  -> the six searches (B1-B6) -> R3 (cut off) or R4 (nothing found)
  -> compare every current bundle of every candidate -> safeguards and
  accept rules -> rule-outs -> boxes -> R5 to R9
  -> the decision, its audit record, and the listing's searchable index entry.

It never writes to the database: what earlier records of the batch created is
kept in a BatchOverlay, and ingestion writes the whole plan in one transaction.
"""

from dataclasses import dataclass, field

from src.resolution.staged.accept_rules import AcceptRules
from src.resolution.staged.batch_overlay import BatchOverlay
from src.resolution.staged.boxes import BoxSorter
from src.resolution.staged.decision import (DECISION_WORD, audit_id, audit_record, build_record,
                                            index_entry)
from src.resolution.staged.decision_rules import OUTCOME, DecisionRules
from src.resolution.staged.evidence import BundleComparer
from src.resolution.staged.ids import RandomIds
from src.resolution.staged.known_listing import KnownListingCheck
from src.resolution.staged.policy import DEFAULT_POLICY
from src.resolution.staged.records import RecordCleaner
from src.resolution.staged.rule_outs import RuleOuts
from src.resolution.staged.safeguards import Safeguards, building_context, has_unit_sign, major_conflicts
from src.resolution.staged.searches import CandidateFinder


class ResolutionError(ValueError):
    """The batch cannot be resolved (R0: two places claim one listing)."""

    def __init__(self, code, observation_id):
        super().__init__(f"{code}: {observation_id}")
        self.code, self.observation_id = code, observation_id


@dataclass
class RecordOutcome:
    incoming: dict      # the clean record
    result: dict        # everything the rules worked out (for checks and reports)
    record: dict        # the IdentityDecision of Part A 10
    commit: dict        # the place the record is assigned to
    fallback_key: str | None = None


@dataclass
class BatchResolution:
    batch: dict
    policy: object
    overlay: BatchOverlay
    outcomes: list = field(default_factory=list)

    def new_places(self):
        domain = self.batch["query_context"]["domain"]
        places = self.overlay.added.places
        return [{"poi_id": o.commit["assigned_poi_id"], "domain": domain, "status": o.commit["status"],
                 "possible_duplicate_of": places[o.commit["assigned_poi_id"]].get("possible_duplicate_of")}
                for o in self.outcomes if o.commit["created"]]

    def index_entries(self):
        """One entry per record: its listing's newest version after this
        batch. Storage keeps one index row per stored record, so when an older
        record expires, the listing stays searchable through a newer one.
        Records with no listing ID get none (the shared format needs an ID)."""
        fallback = {}
        for o in self.outcomes:
            if o.fallback_key:
                fallback[o.commit["source_key"]] = o.fallback_key
        entries = []
        for o in self.outcomes:
            key = o.commit["source_key"]
            if key[0] == "no-id":
                continue
            entry = index_entry(self.overlay.source_current(key), o.commit["assigned_poi_id"], fallback.get(key))
            entry["observation_id"] = o.record["observation_ref"]["observation_id"]
            entries.append(entry)
        return entries

    def plan_dict(self):
        """The plan in the shared format, as plain data."""
        return {
            "assignments": [{"observation_id": o.record["observation_ref"]["observation_id"],
                             "poi_id": o.commit["assigned_poi_id"],
                             "decision": DECISION_WORD[o.record["rule_id"]],
                             "confidence": None,
                             "merge_audit_id": audit_id(o.record["observation_ref"])}
                            for o in self.outcomes],
            "new_pois": self.new_places(),
            "audits": [audit_record(o.record, o.commit["assigned_poi_id"], self.policy) for o in self.outcomes],
            "match_index": self.index_entries(),
        }

    def to_plan(self):
        """The shared ResolutionPlan. Needs the storage side's support for
        unresolved places, empty confidence, audit records and the match index
        (the proposed changes to the shared models and storage)."""
        from src.models.resolution import ResolutionPlan
        return ResolutionPlan.model_validate(self.plan_dict())


class StagedResolver:
    def __init__(self, policy=DEFAULT_POLICY, ids=None):
        self.policy = policy
        self.ids = ids or RandomIds()
        self.cleaner = RecordCleaner(policy)
        self.known = KnownListingCheck(policy)
        self.finder = CandidateFinder(policy)
        self.comparer = BundleComparer(policy)
        self.safeguards = Safeguards(policy)
        self.accept = AcceptRules(policy)
        self.rule_outs = RuleOuts(policy)
        self.boxes = BoxSorter(policy)
        self.rules = DecisionRules()

    # ---- the shared interface ------------------------------------------------
    def resolve(self, batch, view):
        return self.resolve_detailed(batch, view).to_plan()

    def resolve_detailed(self, batch, view, observe=None):
        """Like resolve, but returns every record's full decision. `observe`,
        if given, is called as observe(incoming, result, record, overlay) for
        each record before its answer is applied (for reports and checks)."""
        data = batch.model_dump(mode="json") if hasattr(batch, "model_dump") else batch
        overlay = BatchOverlay(view, self.policy)
        resolution = BatchResolution(batch=data, policy=self.policy, overlay=overlay)
        mark = self.ids.mark()
        try:
            for obs in data["observations"]:
                incoming = self.cleaner.clean(obs, data)
                result = self.decide(incoming, overlay)
                if result["rule"] == "R0":
                    raise ResolutionError(result["error"], obs["observation_id"])
                record = build_record(incoming, result, self.policy)
                if observe is not None:
                    observe(incoming, result, record, overlay)
                fkey = self.known.fallback.key_for(incoming)
                commit = self.apply(overlay, incoming, result, record, fkey)
                resolution.outcomes.append(RecordOutcome(incoming, result, record, commit, fkey))
        except ResolutionError:
            self.ids.restore(mark)
            raise
        return resolution

    # ---- one record ------------------------------------------------------------
    def decide(self, incoming, view):
        """Returns a plain dict with the rule and everything behind it."""
        hit = self.known.check(incoming, view)
        if hit:
            return hit

        candidates, search = self.finder.find(incoming, view)
        rule = self.rules.first(self.rules.after_searches, {"search": search, "candidates": candidates})
        if rule:
            return {"rule": rule, "candidates": candidates if rule == "R3" else {}, "search": search,
                    "entries": {}}

        compared = {}
        for poi_id in candidates:
            entries = self.comparer.compare_candidate(incoming, view, poi_id)
            if view.alias_hit(poi_id, incoming["name"]):
                for c in entries:
                    if c["evidence"]["name"] not in ("EXACT_NORMALIZED", "TOKEN_EQUIVALENT",
                                                     "CORE_EQUIVALENT", "BRANCH_EQUIVALENT"):
                        c["evidence"]["name"] = "KNOWN_ALIAS"        # P1 (Part A 9.1)
            for c, b in zip(entries, view.place_bundles(poi_id)):
                a = b["address"]
                c["_stored_unit"] = a["unit"] if a["status"]["unit"] == "PRESENT" else None
                c["_stored_has_unit_sign"] = has_unit_sign(a)
            compared[poi_id] = entries
        ctx = building_context(compared)

        infos = {}
        for poi_id, entries in compared.items():
            conflicts = sorted({k for c in entries for k in major_conflicts(c["evidence"])})
            x3 = view.is_verified_different(poi_id, incoming["provider_id"], incoming["provider_record_id"])
            for c in entries:
                failed_safeguards, required = self.safeguards.evaluate(incoming, c, ctx, poi_id, view)
                ok, label, failed = self.accept.evaluate(c["evidence"], conflicts, failed_safeguards,
                                                         required, only_candidate=len(compared) == 1)
                c.update({"p0_ok": ok, "p0_failed": failed, "accept_rule_name": label,
                          "failed_safeguards": failed_safeguards, "unit_required": required,
                          "conflicts": major_conflicts(c["evidence"]),
                          "ruled_out_by": self.rule_outs.first(c["evidence"], x3)})
            place = view.place(poi_id)
            infos[poi_id] = {"bundles": entries, "conflicts": conflicts, "status": place["status"],
                             "possible_duplicate_of": place.get("possible_duplicate_of"),
                             "emptied_providers": place.get("emptied_providers", set())}

        boxes = self.boxes.sort(infos)
        rule = self.rules.first(self.rules.after_boxes, {"boxes": boxes, "infos": infos})
        return {"rule": rule, "candidates": candidates, "search": search,
                "entries": infos, "boxes": boxes,
                "past_possible_duplicate": self.boxes.possible_duplicate.match_past_it(rule, boxes, infos)}

    def apply(self, overlay, incoming, result, record, fallback_key=None):
        """What the answer does (Part A 11.2), inside the batch overlay only."""
        rule = result["rule"]
        if rule in ("R1", "R2"):
            record["drift_flags"] = overlay.reuse(incoming, result["key"])
            poi, created, key = result["poi_id"], False, result["key"]
        elif rule == "R5":
            poi, created = result["boxes"]["PASSES"][0], False     # reuse, not a merge
            key = overlay.attach(incoming, poi, fallback_key)
        elif OUTCOME[rule] == "NEW":
            poi, created = self.ids.new_place_id(), True
            overlay.new_place(poi, incoming, rule, fallback_key=fallback_key)
            key = overlay.added.places[poi]["source_keys"][0]
        else:                                                      # AMBIGUOUS: new unresolved place
            poi, created = self.ids.new_place_id(), True
            unsure_of = result["boxes"]["STILL_POSSIBLE"][0] if rule == "R8" else None
            overlay.new_place(poi, incoming, rule, status="unresolved",
                              possible_duplicate_of=unsure_of, fallback_key=fallback_key)
            key = overlay.added.places[poi]["source_keys"][0]
        return {"observation_ref": incoming["ref"], "assigned_poi_id": poi, "created": created,
                "status": overlay.place(poi)["status"], "source_key": key}
