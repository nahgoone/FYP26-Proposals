"""Step 3 of Part A: the six searches (Part A 8.2 to 8.4).

Each search finds possible places, never matches. Every search that has the
input it needs is run; a place found by any search is a candidate, counted
once with every reason it was found (Part A 8.2 "count places, not hits").
Each search keeps at most MAX_CANDIDATES places and asks for one more, so it
knows when it was cut off (Part A 8.4). Only the location search (case 1) and
the address search (case 2) can be "complete enough" when cut off.
"""

from src.resolution.staged.cleaning import haversine_m
from src.resolution.staged.policy import (ACCEPT_RADIUS_M, CONFLICT_RADIUS_M, MAX_CANDIDATES,
                                          SEARCH_RADIUS_M, T4_ACCEPT_RADIUS_M)


def _limit(ordered):
    """Keep MAX_CANDIDATES; one more than that means the search was cut off."""
    return ordered[:MAX_CANDIDATES], len(ordered) > MAX_CANDIDATES


def _by_place(hits):
    out = {}
    for poi_id, bundle in hits:
        out.setdefault(poi_id, []).append(bundle)
    return out


def _points(view, poi_id):
    return [b["point"] for b in view.place_bundles(poi_id) if b["point"] is not None]


class Search:
    """One search. `run` returns None when the record lacks the input, else
    (place_ids, cut_off, complete_enough, extra)."""
    name = ""
    skip_reason = ""

    def run(self, record, view, accept_m):
        raise NotImplementedError


class LocationSearch(Search):
    """B1: at least one stored point within the search radius, nearest first."""
    name, skip_reason = "location", "no valid point"

    def run(self, record, view, accept_m):
        if record["point"] is None:
            return None
        nearest = {}
        for poi_id, b in view.bundles_near(record["point"], SEARCH_RADIUS_M):
            d = haversine_m(record["point"], b["point"])
            if poi_id not in nearest or d < nearest[poi_id]:
                nearest[poi_id] = d
        kept, cut_off = _limit(sorted((d, p) for p, d in nearest.items()))
        last = kept[-1][0] if kept else None
        # Complete enough (case 1): the farthest returned place is already
        # beyond the accept radius.
        complete = (not cut_off) or (last is not None and last > accept_m)
        return [p for _, p in kept], cut_off, complete, last


class NameSearch(Search):
    """B2: the same exact name key or token name key, or a trusted alias. With
    coordinates: same-name places within the conflict radius, plus same-name
    places with no coordinates (Part A 8.3)."""
    name, skip_reason = "name", "empty name key"

    def run(self, record, view, accept_m):
        exact, token = record["name"]["exact_key"], record["name"]["token_key"]
        if not exact and not token:
            return None
        places = {p for p, _ in view.bundles_by_name(exact, token)}
        places |= set(view.places_by_alias(exact, token))
        hits = []
        for poi_id in places:
            points = _points(view, poi_id)
            if record["point"] is not None:
                if points:
                    d = min(haversine_m(record["point"], p) for p in points)
                    if d > CONFLICT_RADIUS_M:
                        continue
                    hits.append((0, d, poi_id))
                else:
                    hits.append((1, 0.0, poi_id))
            else:
                hits.append((0, 0.0, poi_id))     # no coordinates: whole store
        kept, cut_off = _limit(sorted(hits))
        return [p for _, _, p in kept], cut_off, False, None


class AddressSearch(Search):
    """B3: the same house number + street (any unit, any designator)."""
    name, skip_reason = "address", "no readable house number and street"

    def run(self, record, view, accept_m):
        a = record["address"]
        if a["status"]["house_number"] != "PRESENT" or a["status"]["street"] != "PRESENT":
            return None
        first, rest = [], []
        for poi_id, bundles in _by_place(view.bundles_by_address(a["house_number"], a["street"])).items():
            matching = [b["address"] for b in bundles]
            if a["status"]["unit"] == "PRESENT" and not any(self.first_part(a, s) for s in matching):
                rest.append(poi_id)
            else:
                first.append(poi_id)
        kept, cut_off = _limit(sorted(first) + sorted(rest))
        # Complete enough (case 2): the incoming record has a parsed unit and
        # the first part (same unit, missing or unparsed unit, or building not
        # clearly the same) is not itself cut off.
        complete = (not cut_off) or (a["status"]["unit"] == "PRESENT" and len(first) <= MAX_CANDIDATES)
        return kept, cut_off, complete, None

    @staticmethod
    def first_part(incoming, stored):
        """Only a clear difference puts a place in the second part (Part A 8.4):
        two readable designators that differ, or a different unit in the same
        building. A designator that is unreadable, or on one side only, is no
        clear difference."""
        states = {incoming["status"]["designator"], stored["status"]["designator"]}
        if states == {"PRESENT"} and incoming["designator"] != stored["designator"]:
            return False
        if states not in ({"PRESENT"}, {"MISSING"}):
            return True
        return (stored["status"]["unit"] in {"MISSING", "UNPARSED"}
                or stored["unit"] == incoming["unit"])


class PostcodeSearch(Search):
    """B4: the same full Singapore postcode. Never complete enough."""
    name, skip_reason = "postcode", "no postcode read"

    def run(self, record, view, accept_m):
        a = record["address"]
        if a["status"]["postcode"] != "PRESENT":
            return None
        hits = sorted({p for p, _ in view.bundles_by_postcode(record["country"], a["postcode"])})
        kept, cut_off = _limit(hits)
        return kept, cut_off, False, None


class PhoneSearch(Search):
    """B5: the same validated number, the extension part of the key."""
    name, skip_reason = "phone", "no validated phone"

    def run(self, record, view, accept_m):
        key = record["phone"]["key"]
        if not key:
            return None
        kept, cut_off = _limit(sorted({p for p, _ in view.bundles_by_phone(key)}))
        return kept, cut_off, False, None


class WebsiteSearch(Search):
    """B6: the same cleaned full business web address (never a listing link)."""
    name, skip_reason = "website", "no business website"

    def run(self, record, view, accept_m):
        url = record["url"]
        if url["status"] != "PRESENT" or url["kind"] != "business":
            return None
        kept, cut_off = _limit(sorted({p for p, _ in view.bundles_by_website(url["key"])}))
        return kept, cut_off, False, None


ALL_SEARCHES = (LocationSearch, NameSearch, AddressSearch, PostcodeSearch, PhoneSearch, WebsiteSearch)


class CandidateFinder:
    """Runs every search in Part A's order and puts the candidates together."""

    def __init__(self, policy, searches=ALL_SEARCHES):
        self.policy = policy
        self.searches = [s() for s in searches]

    def find(self, record, view):
        """Returns (candidates, report). candidates: poi_id -> [search names]."""
        accept = T4_ACCEPT_RADIUS_M if self.policy.t4_large_places else ACCEPT_RADIUS_M
        report = {"completed": [], "skipped": {}, "counts": {}, "cut_off": {},
                  "complete_enough": {}, "last_location_distance_m": None}
        found = {}
        for search in self.searches:
            outcome = search.run(record, view, accept)
            if outcome is None:
                report["skipped"][search.name] = search.skip_reason
                continue
            hits, cut_off, complete_enough, extra = outcome
            report["completed"].append(search.name)
            report["counts"][search.name] = len(hits)
            report["cut_off"][search.name] = cut_off
            report["complete_enough"][search.name] = complete_enough
            if search.name == "location":
                report["last_location_distance_m"] = extra
            for poi_id in hits:
                found.setdefault(poi_id, []).append(search.name)
        report["any_cut_off"] = any(report["cut_off"].values())
        report["all_complete_enough"] = all(
            (not report["cut_off"][n]) or report["complete_enough"][n] for n in report["completed"])
        # Sorted only so that results repeat the same way; sorting never picks a winner.
        return {p: found[p] for p in sorted(found)}, report
