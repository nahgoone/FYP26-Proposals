"""The decision for one record (Part A 10), its audit record (Part A 11.4) and
what goes into the shared ResolutionPlan.

The full decision record holds no names, addresses or other provider values;
it keeps rule IDs, reason codes, evidence words, boxes, record IDs and
distances in metres. The audit record keeps the same (Part A 11.4); the
distances can be left out with policy.audit_keeps_distances.
"""

import copy
import hashlib

from src.resolution.staged.decision_rules import OUTCOME, REASON
from src.resolution.staged.policy import VERSIONS

FIELDS = ("name", "address", "building", "unit", "postcode", "spatial",
          "distance_m", "category", "phone", "website")

# Decision words in the shared format (to agree with storage). "ambiguous" is
# the word storage already treats as an unsure answer.
DECISION_WORD = {"R1": "exact_provider_id", "R2": "match", "R5": "match",
                 "R4": "new_entity", "R9": "new_entity",
                 "R3": "ambiguous", "R6": "ambiguous", "R7": "ambiguous", "R8": "ambiguous"}


def _bundle_entry(c):
    return {"bundle_ref": c["bundle_ref"], "evidence": c["evidence"],
            "accept_rule": c["accept_rule_name"] if c["p0_ok"] else None,
            "ruled_out_by": c["ruled_out_by"], "conflicts": c["conflicts"],
            "failed_safeguards": c["failed_safeguards"],
            "unit_required": c["unit_required"],
            "not_evaluated": c["not_evaluated"], "flags": c["flags"]}


def build_record(incoming, result, policy, drift_flags=None):
    """The IdentityDecision of Part A 10. assigned_poi_id stays null: storage
    fills it after confirming or creating the place."""
    rule = result["rule"]
    rec = {
        "observation_ref": incoming["ref"],
        "outcome": OUTCOME[rule],
        "selected_poi_id": None,
        "assigned_poi_id": None,
        "rule_id": rule,
        "reason_code": REASON[rule],
        "source_assignment_reused": rule in ("R1", "R2"),
        "flags": [],
        "candidate_poi_ids": [],
        "candidate_reasons": {},
        "candidate_evidence": [],
        "search": None,
        "drift_flags": drift_flags or [],
        "versions": {**{k: VERSIONS[k] for k in ("normalization", "identity_policy", "taxonomy")},
                     "config": policy.config_label,
                     "address_parser": VERSIONS["address_parser"],
                     "phone_validator": VERSIONS["phone_validator"],
                     "run": policy.name},
    }
    if rule in ("R1", "R2"):
        rec["selected_poi_id"] = result["poi_id"]
        rec["candidate_poi_ids"] = [result["poi_id"]]
        rec["candidate_evidence"] = [{"candidate_poi_id": result["poi_id"],
                                      "evidence": {f: "NOT_EVALUATED" for f in FIELDS if f != "distance_m"},
                                      "box": None, "accept_rule": None}]
        return rec

    s = result["search"]
    last = s["last_location_distance_m"]
    rec["search"] = {"completed": s["completed"], "skipped": sorted(s["skipped"]),
                     "skipped_reasons": s["skipped"], "counts": s["counts"],
                     "cut_off": s["any_cut_off"], "complete_enough": s["all_complete_enough"],
                     "cut_off_by_search": s["cut_off"],
                     # rounded in the record only, never in the comparison
                     "last_location_distance_m": None if last is None else round(last, 2)}
    rec["candidate_poi_ids"] = sorted(result["candidates"])
    rec["candidate_reasons"] = result["candidates"]

    flags = set()
    for poi_id, i in result.get("entries", {}).items():
        entry = {"candidate_poi_id": poi_id, "candidate_status": i["status"],
                 "box": i["box"], "accept_rule": i["accept_rule"],
                 "conflicts": i["conflicts"],
                 "failed_safeguards": sorted({g for b in i["bundles"] for g in b["failed_safeguards"]}),
                 "ruled_out_by": {b["bundle_ref"]: b["ruled_out_by"] for b in i["bundles"]},
                 "bundles": [_bundle_entry(b) for b in i["bundles"]]}
        rec["candidate_evidence"].append(entry)
        for b in i["bundles"]:
            flags.update(b["flags"])
    if rule == "R5":
        winner = result["boxes"]["PASSES"][0]
        rec["selected_poi_id"] = winner
        # Any listing of the matched place counts, not only the one that passed,
        # and also one that was emptied by the end-of-project clear.
        place = result["entries"][winner]
        if (any(b["same_provider_other_id"] for b in place["bundles"])
                or incoming["provider_id"] in place.get("emptied_providers", ())):
            flags.add("SAME_PROVIDER_DUPLICATE_LISTING")      # Part A 8.1
    rec["flags"] = sorted(flags)
    return rec


def audit_id(observation_ref):
    """One audit record per decision; the same record always gets the same ID."""
    text = observation_ref["batch_id"] + "\x1f" + observation_ref["observation_id"]
    return "audit_" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:32]


def audit_record(rec, assigned_poi_id, policy):
    """The decision record as kept permanently (Part A 11.4): no provider
    values; distances in metres, unless the policy leaves them out."""
    out = copy.deepcopy(rec)
    out["assigned_poi_id"] = assigned_poi_id
    if not policy.audit_keeps_distances:
        if out.get("search"):
            out["search"]["last_location_distance_m"] = None
        for entry in out["candidate_evidence"]:
            for b in entry.get("bundles", []):
                b["evidence"]["distance_m"] = None
    return {"merge_audit_id": audit_id(rec["observation_ref"]),
            "observation_id": rec["observation_ref"]["observation_id"],
            "poi_id": assigned_poi_id,
            "outcome": rec["outcome"], "rule_id": rec["rule_id"], "reason_code": rec["reason_code"],
            "candidate_poi_ids": rec["candidate_poi_ids"],
            "policy_version": VERSIONS["identity_policy"] + "/" + policy.config_label,
            "decision_json": out}


def index_entry(bundle, poi_id, fallback_key=None):
    """The searchable copy of a listing's newest version, for storage's match
    index. It is made from provider values, so storage deletes it together
    with the listing's record (retention)."""
    a, url = bundle["address"], bundle["url"]
    point = bundle["point"]
    key = bundle["source_key"]
    return {
        "observation_id": bundle["ref"]["observation_id"],
        "provider_id": bundle["provider_id"],
        "provider_record_id": bundle["provider_record_id"],
        "source_key": list(key),
        "poi_id": poi_id,
        "version": bundle["version"],
        "exact_name_key": bundle["name"]["exact_key"],
        "token_name_key": bundle["name"]["token_key"],
        "house_number": a["house_number"],
        "street": a["street"],
        "country": bundle["country"],
        "postcode": a["postcode"] if a["status"]["postcode"] == "PRESENT" else None,
        "phone_key": bundle["phone"]["key"],
        "website_key": url["key"] if url["kind"] == "business" else None,
        "latitude": point[0] if point else None,
        "longitude": point[1] if point else None,
        "fallback_key": fallback_key,
        "bundle": {k: v for k, v in bundle.items() if k != "source_key"},
    }
