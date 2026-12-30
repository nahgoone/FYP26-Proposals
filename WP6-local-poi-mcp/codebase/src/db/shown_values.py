"""Shown values: which source's value the app shows for each field of a place.

Follows Match Guide Part A, Section 11.6. Every shown value is one whole value
from one record, returned together with that record's IDs; values of two
sources are never combined. The order of sources stands in ALL_FIELDS only.

    from src.db.shown_values import ShownValueChooser
    shown = ShownValueChooser().choose(records)      # the records of one place

A record is a plain dict with the field names of the shared batch format
(coordinates is one dict, categories is one list), plus its batch_id and, if
known, its version. A listing with no provider record ID is given under its
internal name (Part A 8.1). Give the stored observations, not the copies in
the match index: a listing that comes back with only a new rating makes no
new version, so the index keeps the old rating.

Nothing here reads or writes the database, and matching never uses it.
"""

from dataclasses import dataclass
from datetime import datetime

SHOWN_VALUE_VERSION = "shown-value-dev-01"   # the name of this order of sources

GOOGLE, OSM, YELP = "serpapi-google-maps", "openstreetmap", "serpapi-yelp"

# What is saved with each shown value, next to the version name.
SOURCE_FIELDS = ("batch_id", "observation_id", "provider_id", "provider_record_id",
                 "version", "observed_at")


# ---- small helpers -------------------------------------------------------------

def has_value(value):
    """An empty text, list or dict is no value. The numbers 0 and 0.0 are values."""
    if isinstance(value, str):
        return bool(value.strip())
    return value is not None and value != [] and value != {}


def seen_at(record):
    """observed_at as a time, so that two ways of writing one moment are equal."""
    value = record["observed_at"]
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if isinstance(value, str) else value


def newest_records(records):
    """The newest record of each listing, the listing seen last first. Older
    records of a listing are history and never fill a gap. Equal times: within
    one listing the later record in the list counts (it was saved last);
    between listings the smaller provider_record_id comes first."""
    newest = {}
    for record in records:
        listing = record["provider_id"], record["provider_record_id"]
        if listing not in newest or seen_at(record) >= seen_at(newest[listing]):
            newest[listing] = record
    by_id = sorted(newest.values(), key=lambda r: r["provider_record_id"])
    return sorted(by_id, key=seen_at, reverse=True)      # equal times keep the ID order


def in_source_order(records, providers):
    """The records of the first provider, then of the second, and so on. A
    provider that is not in the list is never shown for this field."""
    return [r for provider in providers for r in records if r["provider_id"] == provider]


# ---- the choice for one place ----------------------------------------------------

@dataclass(frozen=True)
class ShownValue:
    """One whole value and the record it came from."""
    value: object
    source: dict
    order_version: str = SHOWN_VALUE_VERSION

    @classmethod
    def of(cls, record, field):
        return cls(record[field], {name: record.get(name) for name in SOURCE_FIELDS})


class SingleField:
    """The first record, in the order of sources, that has a value for the field."""

    def __init__(self, field, *providers):
        self.field, self.providers = field, providers

    def choose(self, records):
        for record in in_source_order(records, self.providers):
            if has_value(record.get(self.field)):
                return {self.field: ShownValue.of(record, self.field)}
        return {self.field: None}


class RatingPair:
    """Rating and review count, always from the same record: the first one that
    has a rating. If that record has no review count, the count stays empty."""

    def __init__(self, *providers):
        self.providers = providers

    def choose(self, records):
        for record in in_source_order(records, self.providers):
            if has_value(record.get("rating")):
                has_count = has_value(record.get("reviews_count"))
                return {"rating": ShownValue.of(record, "rating"),
                        "reviews_count": ShownValue.of(record, "reviews_count") if has_count else None}
        return {"rating": None, "reviews_count": None}


# The order of sources (Part A 11.6). A source that is not named is never shown.
ALL_FIELDS = (
    SingleField("name", OSM, GOOGLE, YELP),
    SingleField("address", GOOGLE, OSM, YELP),
    SingleField("coordinates", GOOGLE, OSM, YELP),
    SingleField("categories", GOOGLE, OSM, YELP),
    SingleField("phone", GOOGLE, OSM, YELP),
    SingleField("url", GOOGLE, OSM),
    RatingPair(GOOGLE, YELP),
    SingleField("price_level", GOOGLE, YELP),
)


class ShownValueChooser:
    """Chooses every field of one place. To drop a field, take its line out of
    ALL_FIELDS."""

    def __init__(self, fields=ALL_FIELDS):
        self.fields = fields

    def choose(self, records):
        """Returns field name -> ShownValue, or None when no source has a value."""
        current = newest_records(records)
        shown = {}
        for field in self.fields:
            shown.update(field.choose(current))
        return shown
