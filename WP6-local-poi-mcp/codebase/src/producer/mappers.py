"""One mapper per MetaRec place tool: a tool's result item -> the shared
observation fields (Match Guide Part A section 6).

- provider_id: serpapi-google-maps, serpapi-yelp, openstreetmap.
- provider_record_id: Google place_id; Yelp's encoded ID (the place_ids item
  that is not the slug at the end of the listing link, compared after
  URL-decoding); OpenStreetMap <type>/<id> from the link. Never an arbitrary
  list element. No ID -> the item is skipped and reported.
- Missing values stay null; empty coordinates are null, never (0, 0). An
  impossible map point -> the item is skipped and reported.
- url is the business website only; listing links go to extensions.
- categories: Google [type]; Yelp titles; OpenStreetMap key=value pairs from
  tourism, amenity and osm_tag=osm_category, without repeats.
- rating stays on the provider's 0-5 star scale. A rating outside 0-5 or a
  review count that is not a whole number is sent as null, with the original in
  extensions.
- price_level: only the price signs, $ to $$$$ = 1 to 4 (PriceLevel). An amount
  of money stays null. The provider's price text is kept in extensions, next to
  the version name of these price rules.
- retention_class: project-use for Google and Yelp, permanent for OpenStreetMap
  (the approved retention rules).
- Search-describing fields (OpenStreetMap's searched location and radius) go to
  extensions.search_context, never into the address or the point (Part A 6.4).
- Never stored: review text, snippets, highlights.

A new MetaRec tool means a new ToolMapper class and one line in MAPPERS.
"""

import hashlib
import json
import math
import re
from urllib.parse import unquote, urlsplit

NEVER_STORED = {"user_reviews", "snippet", "highlights"}
BATCH_FIELDS = ("name", "address", "coordinates", "categories", "phone", "url",
                "rating", "reviews_count", "price_level")


# ---- small helpers ------------------------------------------------------------

def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256(value) -> str:
    return "sha256:" + hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def present(value) -> bool:
    return value not in (None, "", [], {})


def text_or_none(value):
    return value.strip() if isinstance(value, str) and value.strip() else None


def is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class ImpossiblePoint(ValueError):
    """A map point that is there but cannot be one (Part A 5.3)."""


def coordinates(value):
    """The map point, or None when the provider sent none. A point that is not
    two numbers, or lies outside the globe, is impossible, not missing."""
    if not present(value):
        return None
    if not isinstance(value, dict):
        raise ImpossiblePoint
    lat, lon = value.get("latitude"), value.get("longitude")
    if lat is None and lon is None:
        return None
    if not is_number(lat) or not is_number(lon) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ImpossiblePoint
    return {"latitude": float(lat), "longitude": float(lon)}


def rating_or_none(value):
    """A rating is a number from 0 to 5 (Part A 5.3)."""
    return float(value) if is_number(value) and 0 <= value <= 5 else None


def count_or_none(value):
    """A review count is a whole number, 0 or more."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def original(value):
    """A value kept as it came; a number that JSON cannot write, as text."""
    return str(value) if isinstance(value, float) and not math.isfinite(value) else value


class PriceLevel:
    """The provider's price text -> price_level (Part A 11.6). Only price signs
    are a level. An amount (also a hotel price), a range, any other text or no
    price gives None, never 0: its currency and conditions may be unclear."""

    version = "price-level-dev-01"
    signs = re.compile(r"\${1,4}")

    @classmethod
    def of(cls, text):
        if isinstance(text, str) and cls.signs.fullmatch(text.strip()):
            return len(text.strip())
        return None


# ---- the mappers ----------------------------------------------------------------

class ToolMapper:
    provider_id = ""
    retention_class = ""

    def map(self, item):
        """Returns ((fields, extensions), None) or (None, reason it was skipped)."""
        item = {k: v for k, v in item.items() if k not in NEVER_STORED}
        try:
            mapped, reason = self.map_fields(item)
        except ImpossiblePoint:
            return None, "item with an impossible map point"
        if mapped is None:
            return None, reason
        fields, ext = mapped
        if fields["name"] is None:
            return None, "item without a name"
        fields["price_level"] = PriceLevel.of(item.get("price"))
        if present(item.get("price")):
            ext["price_level_rules"] = PriceLevel.version
        if fields["rating"] is not None:
            ext["rating_scale"] = "provider stars 0-5, unchanged"
        # A rating or review count that is sent as empty keeps its original here.
        for field, key in (("rating", "rating"), ("reviews_count", "reviews")):
            if fields[field] is None and present(item.get(key)):
                ext[f"{field}_original"] = original(item[key])
        return (fields, ext), None

    def map_fields(self, item):
        raise NotImplementedError


class GoogleMapsMapper(ToolMapper):
    provider_id, retention_class = "serpapi-google-maps", "project-use"

    def map_fields(self, item):
        record_id = text_or_none(item.get("place_id"))
        if record_id is None:
            return None, "Google item without place_id"
        fields = {
            "provider_record_id": record_id,
            "name": text_or_none(item.get("title")),
            "address": text_or_none(item.get("address")),
            "coordinates": coordinates(item.get("gps_coordinates")),
            "categories": [item["type"].strip()] if text_or_none(item.get("type")) else [],
            "phone": text_or_none(item.get("phone")),
            "url": text_or_none(item.get("website")),
            "rating": rating_or_none(item.get("rating")),
            "reviews_count": count_or_none(item.get("reviews")),
        }
        ext = {}
        for key in ("data_id", "link", "booking_link", "reviews_link", "photos_link", "thumbnail",
                    "price", "hours", "operating_hours", "open_state", "service_options", "extensions"):
            if present(item.get(key)):
                ext[{"extensions": "google_extensions"}.get(key, key)] = item[key]
        return (fields, ext), None


class YelpMapper(ToolMapper):
    provider_id, retention_class = "serpapi-yelp", "project-use"

    @staticmethod
    def ids(item):
        """Returns (encoded_id, slug), or (None, reason). The slug is the
        place_ids item equal to the end of the link (/biz/<slug>)."""
        pids = [p for p in (item.get("place_ids") or []) if isinstance(p, str) and p]
        path = urlsplit(item.get("link") or "").path
        if "/biz/" not in path:
            return None, "link has no /biz/<slug>"
        tail = unquote(path.rsplit("/biz/", 1)[1])
        slugs = [p for p in pids if unquote(p) == tail]
        others = [p for p in pids if unquote(p) != tail]
        if len(pids) != 2 or len(slugs) != 1 or len(others) != 1:
            return None, f"place_ids not exactly one slug + one encoded ID ({len(pids)} items)"
        return others[0], slugs[0]

    def map_fields(self, item):
        encoded, slug_or_reason = self.ids(item)
        if encoded is None:
            return None, f"Yelp item skipped: {slug_or_reason}"
        cats = []
        for c in item.get("categories") or []:
            title = c.get("title") if isinstance(c, dict) else c
            if text_or_none(title):
                cats.append(title.strip())
        fields = {
            "provider_record_id": encoded,
            "name": text_or_none(item.get("title")),
            # Yelp's own address and map point, when MetaRec's Yelp tool passes
            # them on (the supervisor's approved change); never made up.
            "address": text_or_none(item.get("address")) if isinstance(item.get("address"), str) else None,
            "coordinates": coordinates(item.get("gps_coordinates")),
            "categories": list(dict.fromkeys(cats)),
            "phone": text_or_none(item.get("phone")),
            "url": None,                                  # the link is a Yelp listing, not a website
            "rating": rating_or_none(item.get("rating")),
            "reviews_count": count_or_none(item.get("reviews")),
        }
        ext = {"yelp_slug": slug_or_reason}
        if present(item.get("address")) and not isinstance(item.get("address"), str):
            ext["address_raw"] = item["address"]          # unexpected shape: kept aside, not guessed
        for key in ("link", "reviews_link", "thumbnail", "position", "neighborhoods", "price"):
            if present(item.get(key)):
                ext[key] = item[key]
        if item.get("categories"):
            ext["categories_raw"] = item["categories"]
        return (fields, ext), None


class OsmMapper(ToolMapper):
    provider_id, retention_class = "openstreetmap", "permanent"

    @staticmethod
    def record_id(item):
        parts = urlsplit(item.get("link") or "").path.strip("/").split("/")
        if len(parts) == 2 and parts[0] in {"node", "way", "relation"} and parts[1].isdigit():
            return f"{parts[0]}/{parts[1]}"
        return None

    @staticmethod
    def categories(item):
        pairs = []
        for key in ("tourism", "amenity"):
            if text_or_none(item.get(key)):
                pairs.append(f"{key}={item[key].strip()}")
        if text_or_none(item.get("osm_tag")) and text_or_none(item.get("osm_category")):
            pairs.append(f"{item['osm_tag'].strip()}={item['osm_category'].strip()}")
        return list(dict.fromkeys(pairs))

    def map_fields(self, item):
        record_id = self.record_id(item)
        if record_id is None:
            return None, "OSM item without node/way/relation link"
        fields = {
            "provider_record_id": record_id,
            "name": text_or_none(item.get("title")),
            "address": text_or_none(item.get("address")),
            "coordinates": coordinates(item.get("gps_coordinates")),
            "categories": self.categories(item),
            "phone": text_or_none(item.get("phone")),
            "url": text_or_none(item.get("website")),
            "rating": None, "reviews_count": None,
        }
        ext = {}
        for key in ("link", "stars", "tourism", "amenity", "osm_tag", "osm_category",
                    "opening_hours", "fee"):
            if present(item.get(key)):
                ext[key] = item[key]
        ext["search_context"] = {k: item.get(k) for k in
                                 ("searched_location", "resolved_location", "search_radius_meters")}
        return (fields, ext), None


_GOOGLE, _YELP, _OSM = GoogleMapsMapper(), YelpMapper(), OsmMapper()

# MetaRec tool name -> mapper.
MAPPERS = {"gmap.search": _GOOGLE, "gmap.hotel.search": _GOOGLE, "gmap.attraction.search": _GOOGLE,
           "yelp.search": _YELP,
           "osm.hotel.discover": _OSM, "osm.attraction.discover": _OSM}
