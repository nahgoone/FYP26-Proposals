"""What the matching needs to read from storage, and an in-memory index.

`CandidateLookups` lists the read-only lookups the staged resolver uses
(Part A 8.1 and 8.2). They work at the level of source records: each source
record (one provider listing) has a current *bundle*, the cleaned copy of its
newest version (Part A 8.5). Every lookup returns (poi_id, bundle) pairs or
place IDs; none of them writes.

`BundleIndex` keeps bundles in memory. The batch overlay uses one to hold what
earlier records of the same batch created; the checks use one as a stand-in
for the database. It never touches a database file.

A bundle is the clean record (see records.py) plus:
  source_key  (provider_id, provider_record_id), or ("no-id", "<batch>/<observation>")
  version     1, 2, ... (a new version only when the listing's details changed)
  seen_at     the last time the listing was seen with these details
  bundle_ref  "<provider_id>:<provider_record_id>@v<version>"
"""

from datetime import datetime
from typing import Protocol

from src.resolution.staged.cleaning import haversine_m
from src.resolution.staged.fallback_key import fallback_key_of

DRIFT_FIELDS = (("name", "NAME_CHANGED"), ("address", "ADDRESS_CHANGED"),
                ("coordinates", "LOCATION_CHANGED"), ("phone", "PHONE_CHANGED"),
                ("url", "WEBSITE_CHANGED"), ("categories", "CATEGORY_CHANGED"))


class CandidateLookups(Protocol):
    """Read-only lookups for the staged resolver (to be offered by storage)."""

    # Have we seen this exact listing? (Part A 8.1, rules R0, R1, R2)
    def source_owners(self, source_key) -> set: ...
    def source_current(self, source_key) -> dict | None: ...
    def fallback_key_sources(self, fallback_key) -> list: ...

    # The six searches (Part A 8.2): current bundles that share a key.
    def bundles_near(self, point, radius_m) -> list: ...
    def bundles_by_name(self, exact_key, token_key) -> list: ...
    def bundles_by_address(self, house_number, street) -> list: ...
    def bundles_by_postcode(self, country, postcode) -> list: ...
    def bundles_by_phone(self, phone_key) -> list: ...
    def bundles_by_website(self, website_key) -> list: ...

    # One candidate place (Part A 8.5, 9.1, 9.4).
    def place_bundles(self, poi_id) -> list: ...
    def place(self, poi_id) -> dict | None: ...
    def places_by_alias(self, exact_key, token_key) -> list: ...
    def alias_hit(self, poi_id, name) -> bool: ...
    def is_verified_different(self, poi_id, provider_id, provider_record_id) -> bool: ...


NO_ID = "no-id"      # the internal name of a listing with no listing ID starts with this


def source_key_of(record):
    """The listing's key. A record with no listing ID gets a key of its own
    appearance, so it is never confused with another record."""
    if record["provider_record_id"] is None:
        return (NO_ID, record["ref"]["batch_id"] + "/" + record["ref"]["observation_id"])
    return (record["provider_id"], record["provider_record_id"])


def make_bundle(record, key, version):
    """`seen_at` is the last time the listing was seen with these details. The ID
    is the listing's own: a record without one may have joined it by rule R2."""
    return {"source_key": key, "version": version,
            "bundle_ref": f"{key[0]}:{key[1]}@v{version}", "seen_at": record["observed_at"], **record,
            "provider_record_id": None if key[0] == NO_ID else key[1]}


def emptied_bundle(key, version):
    """A listing whose details were removed by the end-of-project clear (Part A
    15). Its ID and version number stay; it holds nothing to compare with."""
    return {"source_key": key, "version": version, "seen_at": None, "emptied": True,
            "raw": {"categories": []}}


def drift_flags(old_raw, new_raw):
    """Part A 8.1 'same record, changed details': which fields changed."""
    return [flag for field, flag in DRIFT_FIELDS if old_raw.get(field) != new_raw.get(field)]


def is_older(time, than):
    """True only when both times are known and `time` is the earlier one."""
    if time is None or than is None:
        return False
    return _as_time(time) < _as_time(than)


def _as_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value


class ReturningListing:
    """What a record of a known listing does to the listing's current bundle
    (Part A 8.1 and 8.5). "Current" is the newest observed_at, not the record
    loaded last; at equal times, the one saved last.

      flags     which details differ from the current bundle
      current   the listing's current bundle afterwards
      replaced  True when the record's details became the new current version.
                An older record that is loaded late replaces nothing: its
                details stay as history in the stored observation."""

    def __init__(self, current, record, key):
        self.flags = drift_flags(current["raw"], record["raw"])
        late = is_older(record["observed_at"], current["seen_at"])
        self.replaced = bool(self.flags) and not late
        if self.replaced:
            self.current = make_bundle(record, key, current["version"] + 1)
        else:
            self.current = current if late else {**current, "seen_at": record["observed_at"]}


# ---- predicates shared by every implementation ------------------------------

def same_name(b, exact_key, token_key):
    return bool((exact_key and b["name"]["exact_key"] == exact_key) or
                (token_key and b["name"]["token_key"] == token_key))


def same_house_and_street(b, house_number, street):
    return b["address"]["house_number"] == house_number and b["address"]["street"] == street


def same_postcode(b, country, postcode):
    return (b["country"] == country and b["address"]["status"]["postcode"] == "PRESENT"
            and b["address"]["postcode"] == postcode)


def same_phone(b, phone_key):
    return b["phone"]["key"] == phone_key


def same_website(b, website_key):
    return b["url"]["kind"] == "business" and b["url"]["key"] == website_key


class BundleIndex:
    """Places, source records and their bundles, in memory."""

    def __init__(self):
        self.places = {}     # poi_id -> {"poi_id", "status", "created_by", "domains", "source_keys", ...}
        self.sources = {}    # source_key -> {"poi_id", "versions": [bundle, ...]}
        self.claims = {}     # source_key -> set of poi_ids (two owners = R0)
        # Evidence no current provider sends (Part A 9.1, 9.4): kept so that
        # checks can supply it; empty otherwise.
        self.trusted_aliases = {}        # poi_id -> [{"exact_key", "token_key", "source", "date", "language"}]
        self.verified_different = set()  # (poi_id, provider_id, provider_record_id)

    # ---- writing (only the overlay and the checks call these) ----------------
    def new_place(self, poi_id, record, created_by, status="normal", note=None,
                  possible_duplicate_of=None):
        self.places[poi_id] = {
            "poi_id": poi_id, "status": status, "created_by": created_by,
            "domains": {record["domain"]}, "source_keys": [],
            "created_from": record["ref"], "note": note,
        }
        if possible_duplicate_of is not None:
            self.places[poi_id]["possible_duplicate_of"] = possible_duplicate_of
        self.attach(record, poi_id)
        return poi_id

    def attach(self, record, poi_id):
        """Link a listing to a place (MATCH by R5, or a new place)."""
        key = source_key_of(record)
        self.sources[key] = {"poi_id": poi_id, "versions": [make_bundle(record, key, 1)]}
        self.claims.setdefault(key, set()).add(poi_id)
        place = self.places.get(poi_id)
        if place is not None:
            place["source_keys"].append(key)
            place["domains"].add(record["domain"])
        return key

    def add_version(self, key, poi_id, bundle):
        """A newer version of a listing (the same listing with changed details)."""
        self.sources.setdefault(key, {"poi_id": poi_id, "versions": []})["versions"].append(bundle)

    def add_trusted_alias(self, poi_id, name, source, date, language):
        """Only an explicit provider alternative name or independent
        verification, with its source, date and language (Part A 9.1)."""
        from src.resolution.staged.cleaning import clean_name
        n = clean_name(name)
        self.trusted_aliases.setdefault(poi_id, []).append(
            {"exact_key": n["exact_key"], "token_key": n["token_key"],
             "source": source, "date": date, "language": language})

    # ---- reading -------------------------------------------------------------
    def _current(self):
        for key, src in self.sources.items():
            if src["versions"]:
                yield src["poi_id"], src["versions"][-1]

    def source_owners(self, source_key):
        return set(self.claims.get(source_key, set()))

    def source_current(self, source_key):
        src = self.sources.get(source_key)
        return src["versions"][-1] if src and src["versions"] else None

    def fallback_key_sources(self, fallback_key):
        return [(b["source_key"], p) for p, b in self._current() if fallback_key_of(b) == fallback_key]

    def bundles_near(self, point, radius_m):
        return [(p, b) for p, b in self._current()
                if b["point"] is not None and haversine_m(point, b["point"]) <= radius_m]

    def bundles_by_name(self, exact_key, token_key):
        return [(p, b) for p, b in self._current() if same_name(b, exact_key, token_key)]

    def bundles_by_address(self, house_number, street):
        return [(p, b) for p, b in self._current() if same_house_and_street(b, house_number, street)]

    def bundles_by_postcode(self, country, postcode):
        return [(p, b) for p, b in self._current() if same_postcode(b, country, postcode)]

    def bundles_by_phone(self, phone_key):
        return [(p, b) for p, b in self._current() if same_phone(b, phone_key)]

    def bundles_by_website(self, website_key):
        return [(p, b) for p, b in self._current() if same_website(b, website_key)]

    def place_bundles(self, poi_id):
        place = self.places.get(poi_id)
        if place is None:
            return []
        return [self.sources[k]["versions"][-1] for k in place["source_keys"]]

    def place(self, poi_id):
        return self.places.get(poi_id)

    def places_by_alias(self, exact_key, token_key):
        return [p for p in self.trusted_aliases
                if any((exact_key and a["exact_key"] == exact_key) or
                       (token_key and a["token_key"] == token_key)
                       for a in self.trusted_aliases[p])]

    def alias_hit(self, poi_id, name):
        return any((name["exact_key"] and a["exact_key"] == name["exact_key"]) or
                   (name["token_key"] and a["token_key"] == name["token_key"])
                   for a in self.trusted_aliases.get(poi_id, []))

    def is_verified_different(self, poi_id, provider_id, provider_record_id):
        return (poi_id, provider_id, provider_record_id) in self.verified_different
