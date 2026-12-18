"""Cleaning (normalisation) of a record's fields, and the distance between two points.

Follows Match Guide Part A, Section 7.2 (cleaning rules) and 7.4 (address
parts). Every function keeps the raw value and never invents a value: a
missing value stays None, an unreadable one gets the status UNPARSED or
UNKNOWN (Part A 6.3: missing is not disagreement).

Places where Part A's wording had to be read one way to write code are
marked INTERPRETATION.
"""

import math
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

from src.resolution.staged.policy import EARTH_RADIUS_M, VERSIONS

# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------

CURLY_APOSTROPHES = {"’": "'", "‘": "'"}   # ’ and ‘ -> '


def _is_letter_or_digit(ch: str) -> bool:
    """Part A 7.2: accented and non-English letters count as letters.
    Combining marks (category M) are parts of letters, so they count too."""
    return ch.isalnum() or unicodedata.category(ch).startswith("M")


def _collapse(text: str) -> str:
    return " ".join(text.split())


# --------------------------------------------------------------------------
# Names (Part A 7.2, row "Name")
# --------------------------------------------------------------------------

def clean_name(raw):
    """Return the two name keys.

    Order (Part A 7.2): NFC -> casefold -> curly apostrophe to straight ->
    trim and collapse spaces  => exact_name_key (punctuation kept).
    token_name_key additionally turns every non-letter, non-digit into a space.
    Names are never shortened: "Hotel", "Singapore", branch endings stay.
    """
    if raw is None:
        return {"raw": None, "exact_key": None, "token_key": None,
                "version": VERSIONS["normalization"]}
    text = unicodedata.normalize("NFC", raw).casefold()
    for curly, straight in CURLY_APOSTROPHES.items():
        text = text.replace(curly, straight)
    exact = _collapse(text)
    token = _collapse("".join(ch if _is_letter_or_digit(ch) else " " for ch in exact))
    # Extra keys for the test switches. They are only READ when a
    # switch is on; the two Part A keys above are unchanged.
    cut = BRANCH_TAG.search(raw)
    before_tag = raw[:cut.start()] if cut and cut.start() > 0 else None
    # An empty key never counts as equal to anything (Part A 8.6) -> None.
    return {"raw": raw, "exact_key": exact or None, "token_key": token or None,
            "core_key": _core_key(raw, fillers=True),
            "branch_token_key": _core_key(before_tag, fillers=False) if before_tag else None,
            "branch_core_key": _core_key(before_tag, fillers=True) if before_tag else None,
            "version": VERSIONS["normalization"]}


def _core_key(raw, fillers):
    """Token key with accents removed; with fillers=True also without the
    filler words and phrases (test switches only)."""
    text = unicodedata.normalize("NFKD", raw)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = unicodedata.normalize("NFC", text).casefold()
    for curly, straight in CURLY_APOSTROPHES.items():
        text = text.replace(curly, straight)
    words = "".join(ch if _is_letter_or_digit(ch) else " " for ch in text).split()
    if fillers:
        for phrase in NAME_FILLER_PHRASES:
            n, i, kept = len(phrase), 0, []
            while i < len(words):
                if tuple(words[i:i + n]) == phrase:
                    i += n
                else:
                    kept.append(words[i]); i += 1
            words = kept
        words = [w for w in words if w not in NAME_FILLER_WORDS]
    return " ".join(words) or None


# --------------------------------------------------------------------------
# Address parts (Part A 7.2 rows "Address", "Unit and postcode",
# "Building designator"; Part A 7.4)
# --------------------------------------------------------------------------

LOCALITY_LIST = ("singapore",)          # "a fixed list that starts with 'singapore'"
STREET_SWAPS = {"road": "rd", "street": "st", "avenue": "ave", "boulevard": "blvd"}
# Test switch street_word_swaps: extra whole-word swaps for the STREET
# only (never building designators, units or localities). Sources: Singapore
# road-sign abbreviations (Wikipedia, "Road names in Singapore", W18) and the
# forms seen in both pilots (Google writes e, w, n, s, dr, jln, ln, ter).
EXTRA_STREET_SWAPS = {
    "east": "e", "west": "w", "north": "n", "south": "s", "drive": "dr", "jalan": "jln",
    "lane": "ln", "terrace": "ter",
    "crescent": "cres", "close": "cl", "place": "pl", "square": "sq", "highway": "hway",
    "central": "ctrl", "upper": "upp", "mount": "mt", "lorong": "lor", "bukit": "bt",
    "kampong": "kg", "tanjong": "tg"}
# Test switch name_filler_words: removed before the extra name
# comparison only. Phrases are whole-word sequences; "by" alone is never removed.
NAME_FILLER_WORDS = {"singapore", "hotel", "restaurant"}
NAME_FILLER_PHRASES = (("by", "ihg"), ("by", "shangri", "la"))
# Test switch name_branch_tag: a branch tag starts at "(", "@" or " - ".
BRANCH_TAG = re.compile(r"\(|@|\s[-\u2013\u2014]\s")

# A unit written floor-unit: optional letters + floor number, dash, unit number
# with an optional letter. Examples: 02-15, 2-15, B1-05, B4-62, 01-205.
UNIT_BODY = re.compile(r"(?P<floor>[A-Za-z]{0,2}\d{1,3})-(?P<num>\d{1,4})(?P<suffix>[A-Za-z]?)")

# A unit marked by "#" or the word "unit"/"units", wherever it is.
# The body may carry extra pieces with no spaces ("/02", ",03,04"); those make
# it a range or several units, which is UNPARSED (Part A 7.2).
MARKED_UNIT = re.compile(
    r"(?:#|\bunits?\b\s*#?)\s*(?P<body>[A-Za-z0-9][A-Za-z0-9\-/]*(?:,\d+[A-Za-z]?)*)",
    re.IGNORECASE,
)

# An unmarked unit that forms a whole comma piece on its own, e.g.
# "370 Example Rd, B1-20/21, Singapore 100370".   INTERPRETATION:
# Part A says to take the unit out "wherever" it is but its examples all carry
# "#" or "Unit"; a later piece that is only a floor-unit is read as a unit.
UNMARKED_UNIT_PIECE = re.compile(r"[A-Za-z]{0,2}\d{1,3}-\d{1,4}[A-Za-z]?(?:[/,][A-Za-z0-9\-]+)*")

POSTCODE = re.compile(r"(?<!\d)(\d{6})(?!\d)")

DESIGNATOR = re.compile(r"(?:(?:tower|block|wing|building) (?:[a-z]|\d+)|(?:north|south|east|west) wing)")


def clean_part(text, extra_swaps=False):
    """Part A 7.2 step (5): NFC, lower-case, punctuation to spaces, collapse
    spaces, whole-word swaps road->rd, street->st, avenue->ave, boulevard->blvd.
    extra_swaps=True (test switch street_word_swaps, street only) adds
    EXTRA_STREET_SWAPS."""
    if text is None:
        return None
    text = unicodedata.normalize("NFC", text).lower()
    text = "".join(ch if _is_letter_or_digit(ch) else " " for ch in text)
    words = [STREET_SWAPS.get(w, w) for w in text.split()]
    if extra_swaps:
        words = [EXTRA_STREET_SWAPS.get(w, w) for w in words]
    return " ".join(words) or None


def _pad_unit(match):
    """Pad floor and unit number to at least two digits; keep letters.
    "#2-15" -> 02-15, "#B1-05" -> B1-05 (Part A 7.2)."""
    floor = match.group("floor")
    floor = floor.zfill(2) if floor.isdigit() else floor.upper()
    num = match.group("num").zfill(2)
    return f"{floor}-{num}{match.group('suffix').upper()}"


def _read_unit_body(body):
    """One unit -> ("02-15", "PRESENT"); a range or several -> (None, "UNPARSED")."""
    m = UNIT_BODY.fullmatch(body)
    if m:
        return _pad_unit(m), "PRESENT"
    return None, "UNPARSED"


def _empty_address(raw, country, status="MISSING"):
    parts = ("house_number", "street", "designator", "locality", "unit", "postcode")
    return {
        "raw": raw, "country": country,
        "house_number": None, "street": None, "designator": None,
        "locality": None, "unit": None, "postcode": None,
        "status": {p: status for p in parts},
        "unit_mentioned": False, "cleaned_address": None,
        "leftover": [], "shape": "empty", "notes": [],
        "parser_version": VERSIONS["address_parser"],
    }


def parse_address(raw, country=None, extra_swaps=False):
    """Read the parts of one address string. `country` is "SG" or None.

    Returns a dict with every part, its status (PRESENT, MISSING, UNPARSED or
    UNKNOWN), the cleaned address (house number + street + designator), the
    shape (comma / no_comma) and notes.
    """
    if raw is None or not raw.strip():
        return _empty_address(raw, country)

    out = _empty_address(raw, country)
    status = out["status"]
    notes = out["notes"]
    text = unicodedata.normalize("NFC", raw)

    # ---- Step (1a): take out units marked by "#" or "unit", wherever they are.
    marked = list(MARKED_UNIT.finditer(text))
    if marked:
        out["unit_mentioned"] = True
        if len(marked) > 1:
            status["unit"] = "UNPARSED"          # several units
            notes.append("SEVERAL_UNITS")
        else:
            out["unit"], status["unit"] = _read_unit_body(marked[0].group("body"))
            if status["unit"] == "UNPARSED":
                notes.append("UNIT_RANGE_OR_LIST")
        text = MARKED_UNIT.sub(" ", text)
    elif re.search(r"#|\bunits?\b", text, re.IGNORECASE):
        # A unit marker with nothing readable after it: keep unit_mentioned.
        out["unit_mentioned"] = True
        status["unit"] = "UNPARSED"
        notes.append("UNIT_MARKER_UNREADABLE")
        text = re.sub(r"#|\bunits?\b", " ", text, flags=re.IGNORECASE)

    # ---- Step (1b): take out the postcode (six digits), wherever it is,
    # but never the first word (that is the house number position).
    # INTERPRETATION: the six-digit text is always taken out of the
    # address before splitting, but its VALUE is read only when the country
    # is known (Part A 7.2: "read a six-digit Singapore postcode only when
    # Singapore context is known"). Otherwise the postcode status is UNKNOWN.
    first_word_end = len(text.split(None, 1)[0]) if text.split() else 0
    codes = [m for m in POSTCODE.finditer(text) if m.start() >= first_word_end]
    if codes:
        if country == "SG" and len(codes) == 1:
            out["postcode"], status["postcode"] = codes[0].group(1), "PRESENT"
        elif country == "SG":
            status["postcode"] = "UNPARSED"
            notes.append("SEVERAL_POSTCODES")
        else:
            status["postcode"] = "UNKNOWN"       # country unknown: not read
        for m in reversed(codes):
            text = text[:m.start()] + " " + text[m.end():]

    # ---- Step (2)/(3): split at commas, or read the no-comma shape.
    pieces = [p.strip() for p in text.split(",")]
    pieces = [p for p in pieces if p]
    if not pieces:
        out["shape"] = "empty"
        return out

    first = pieces[0]
    if len(pieces) > 1:
        out["shape"] = "comma"
        for piece in pieces[1:]:
            cleaned = clean_part(piece)
            if cleaned in LOCALITY_LIST:
                if out["locality"] is None:
                    out["locality"] = cleaned
                elif out["locality"] != cleaned:
                    notes.append("SEVERAL_LOCALITIES")
            elif cleaned and DESIGNATOR.fullmatch(cleaned):
                if out["designator"] is None:
                    out["designator"] = cleaned
                elif out["designator"] != cleaned:
                    status["designator"] = "UNPARSED"
                    notes.append("SEVERAL_DESIGNATORS")
            elif status["unit"] == "MISSING" and UNMARKED_UNIT_PIECE.fullmatch(piece):
                out["unit_mentioned"] = True
                out["unit"], status["unit"] = _read_unit_body(piece)
                notes.append("UNMARKED_UNIT_PIECE")       # a reading of Part A
            else:
                out["leftover"].append(piece)
                if piece[:1].isdigit():
                    notes.append("LEFTOVER_STARTS_WITH_NUMBER")   # e.g. "401 & 403"
    else:
        out["shape"] = "no_comma"
        words = first.split()
        if words and clean_part(words[-1]) in LOCALITY_LIST:
            out["locality"] = clean_part(words[-1])
            words = words[:-1]
        if len(words) > 2:
            tail = clean_part(" ".join(words[-2:]))
            if tail and DESIGNATOR.fullmatch(tail):
                out["designator"] = tail
                words = words[:-2]
        first = " ".join(words)

    # ---- Step (4): the house number is the first word of the first piece
    # if it starts with a digit. "Blk/Block 123" at the start is the house
    # number in HDB addresses (Part A 7.2).
    words = first.split()
    rest = words
    if len(words) >= 2 and words[0].lower().rstrip(".") in {"blk", "block"} and words[1][:1].isdigit():
        # INTERPRETATION: the house number is the number after Blk/Block.
        house_word, rest = words[1], words[2:]
        notes.append("HDB_BLOCK_PREFIX")
    elif words and words[0][:1].isdigit():
        house_word, rest = words[0], words[1:]
    else:
        house_word = None
        if words:
            notes.append("NO_HOUSE_NUMBER")

    if house_word is not None:
        several = len(rest) >= 2 and rest[0] in {"&", "and"} and rest[1][:1].isdigit()
        if re.fullmatch(r"\d+[A-Za-z]?", house_word) and not several:
            out["house_number"] = house_word.lower()
            status["house_number"] = "PRESENT"
        else:
            status["house_number"] = "UNPARSED"      # "10-12", several numbers
            notes.append("HOUSE_NUMBER_UNPARSED")

    # ---- Step (5): clean each part.
    street = clean_part(" ".join(rest), extra_swaps)   # extra swaps: street only
    if street:
        out["street"], status["street"] = street, "PRESENT"
    if out["designator"] and status["designator"] == "MISSING":
        status["designator"] = "PRESENT"
    if out["locality"]:
        status["locality"] = "PRESENT"

    if status["house_number"] == "PRESENT" and status["street"] == "PRESENT":
        out["cleaned_address"] = " ".join(
            p for p in (out["house_number"], out["street"], out["designator"]) if p
        )
    return out


# --------------------------------------------------------------------------
# Coordinates (Part A 7.2 row "Coordinates")
# --------------------------------------------------------------------------

def clean_coordinates(coords):
    """Return ((lat, lng), None), (None, None) when missing, or
    (None, "INVALID_COORDINATES") when supplied but invalid."""
    if coords is None:
        return None, None
    try:
        lat, lng = coords["latitude"], coords["longitude"]
    except (KeyError, TypeError):
        return None, "INVALID_COORDINATES"
    for v in (lat, lng):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return None, "INVALID_COORDINATES"
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None, "INVALID_COORDINATES"
    return (float(lat), float(lng)), None     # precision kept; (0, 0) allowed


# --------------------------------------------------------------------------
# Phone (Part A 7.2 row "Phone"; pinned validator = our own Singapore
# regex "sg-phone-regex-1", user's decision 13 Dec, replacing the library)
# --------------------------------------------------------------------------
# Source: IMDA National Numbering Plan: one uniform 8-digit plan; the first
# digit sets the service: 3 (IP telephony), 6 (fixed), 8 and 9 (mobile).
# Toll-free 1800 + 7 digits and 800 + 7 digits: NOT from those IMDA passages;
# added because real captures contain 1800 numbers (same result as the
# phonenumbers library on all 62 real numbers, 13 Dec).
# Numbers of other countries and numbers with an extension are UNKNOWN
# (never compared): safe, because a phone never decides a match.

PHONE_SEPARATORS = re.compile(r"[\s\-().]")
SG_NUMBER = re.compile(r"(?:\+65|0065)?([3689]\d{7})")
SG_TOLL_FREE = re.compile(r"(?:\+65)?(1800\d{7}|800\d{7})")


def clean_phone(raw, country=None):
    """Convert to E.164 only when the country is known and the pinned
    validator accepts it. A number written with +65 carries its own country.
    Without a country code and without a known country: UNKNOWN."""
    out = {"raw": raw, "key": None, "extension": None, "status": "MISSING",
           "version": VERSIONS["phone_validator"]}
    if raw is None or not str(raw).strip():
        return out
    text = PHONE_SEPARATORS.sub("", str(raw).strip())
    has_code = text.startswith("+") or text.startswith("00")
    if not has_code and country != "SG":
        out["status"] = "UNKNOWN"            # never match across unknown countries
        return out
    if has_code and not (text.startswith("+65") or text.startswith("0065")):
        out["status"] = "UNKNOWN"            # another country: not validated here
        return out
    match = SG_NUMBER.fullmatch(text) or SG_TOLL_FREE.fullmatch(text)
    if not match:
        out["status"] = "UNKNOWN"            # wrong length, wrong first digit, or an extension
        return out
    out["key"] = "+65" + match.group(1)
    out["status"] = "PRESENT"
    return out


# --------------------------------------------------------------------------
# Business URL (Part A 7.2 row "Business URL")
# --------------------------------------------------------------------------

# INTERPRETATION: hosts treated as provider listing links, never
# business websites. The producer already maps url = business website only.
LISTING_HOSTS = ("yelp.com", "google.com", "goo.gl", "openstreetmap.org", "osm.org")
DEFAULT_PORTS = {"http": 80, "https": 443}


def clean_url(raw):
    out = {"raw": raw, "key": None, "host": None, "kind": None, "status": "MISSING"}
    if raw is None or not str(raw).strip():
        return out
    try:
        parts = urlsplit(str(raw).strip())
        port = parts.port
    except ValueError:
        out["status"] = "UNKNOWN"
        return out
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in DEFAULT_PORTS or not host:
        out["status"] = "UNKNOWN"
        return out
    netloc = host if port in (None, DEFAULT_PORTS[scheme]) else f"{host}:{port}"
    out["key"] = urlunsplit((scheme, netloc, parts.path, parts.query, ""))  # fragment removed
    out["host"] = host
    is_listing = any(host == h or host.endswith("." + h) for h in LISTING_HOSTS)
    out["kind"] = "provider_reference" if is_listing else "business"
    out["status"] = "PRESENT"
    return out


# --------------------------------------------------------------------------
# Country (Part A 7.2 "Where the country comes from")
# --------------------------------------------------------------------------

def country_of(raw_address, raw_phone, settings, declared=None):
    """`declared` is the country the producer wrote into the batch, or a test
    fixture's declared country (Part B), when the policy uses it. Otherwise
    country_source "unknown" keeps it unknown, and "record" takes it only from
    the record itself: "Singapore" read as the locality, or a +65 phone."""
    if declared is not None:
        return declared
    if settings.country_source == "record":
        if parse_address(raw_address, None)["locality"] == "singapore":
            return "SG"
        if raw_phone and str(raw_phone).strip().startswith("+65"):
            return "SG"
    return None


# --------------------------------------------------------------------------
# Distance (Part A 8.6; Part B, B.2)
# --------------------------------------------------------------------------

def haversine_m(a, b):
    """Metres between two (lat, lng) points. Earth radius 6,371,000 m; the
    formula's inner value is kept between 0 and 1 (Part A 8.6)."""
    lat1, lng1 = map(math.radians, a)
    lat2, lng2 = map(math.radians, b)
    h = (math.sin((lat2 - lat1) / 2) ** 2
         + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2)
    h = min(1.0, max(0.0, h))
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))
