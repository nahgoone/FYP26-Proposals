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

# One unit (Part A 7.2): a floor, a dash and a unit number. The floor is up to
# two letters, then 1 to 3 digits (02, B1, LG1). The unit number is up to two
# letters, then 1 to 4 digits, then at most one letter (15, 15A, K13).
ONE_UNIT = re.compile(r"(?P<floor>[a-z]{0,2}\d{1,3})\s*-\s*"
                      r"(?P<letters>[a-z]{0,2})(?P<number>\d{1,4})(?P<suffix>[a-z]?)", re.IGNORECASE)
_UNIT = r"[a-z]{0,2}\d{1,3}\s*-\s*[a-z]{0,2}\d{1,4}[a-z]?"
_NUMBER = r"\d{1,5}[a-z]?"                # never six digits: that is a postcode
_MARK = r"(?:#+|\bunits?\b\s*#*)\s*"    # "#" or the word "unit" or "units"
# What makes it several units: another number, unit or single letter after "/",
# "&", "-", "and" or "to"; or a number or unit after a comma with no space.
# "*+" reads the list in one pass and never tries it again in another way, so
# a very long odd text cannot make the reader slow.
_MORE = (rf"(?:\s*[/&\-]\s*(?:{_MARK})?(?:{_UNIT}|{_NUMBER}|[a-z])(?!\w)"
         rf"|\s*(?:and|to)\s*(?:{_MARK})?(?:{_UNIT}|{_NUMBER})(?!\w)"
         r"|\s+(?:and|to)\s+[a-z](?!\w)")
_MARKED_LIST = rf"{_UNIT}{_MORE}|,(?:{_UNIT}|{_NUMBER})(?!\w))*+(?!\w|[/\-]\w)"
_PIECE_LIST = rf"{_UNIT}{_MORE}|,(?:{_UNIT}|{_NUMBER})(?=\s*(?:[,/&\-]|$)))*+"
# A marked unit, anywhere in the address; "other" is the word after a mark that
# is not a unit ("#24", "Unit 17").
MARKED_UNIT = re.compile(rf"{_MARK}(?:(?P<units>{_MARKED_LIST})|(?P<other>[^\s,]+))?", re.IGNORECASE)
# With no mark: a later comma piece that is only a unit, or only a list of units.
UNMARKED_UNIT = re.compile(rf",\s*(?P<units>{_PIECE_LIST})\s*(?=,|$)", re.IGNORECASE)

# A house number is digits with at most one letter. Several of them joined by
# "-", "/", "&", "and" or "to" are UNPARSED (Part A 7.2).
ONE_HOUSE = re.compile(r"\d+[a-z]?", re.IGNORECASE)
SEVERAL_HOUSES = re.compile(r"\d+[a-z]?(?:\s*(?:[-/&]|and|to)\s*\d+[a-z]?)+(?!\w)", re.IGNORECASE)
HDB_PREFIX = re.compile(r"(?:blk|block)\.?\s+(?=\d)", re.IGNORECASE)     # "Blk 51", "Block 51"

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


def _read_unit(text):
    """One unit -> ("02-15", "PRESENT"); several units -> (None, "UNPARSED").
    Letters become capitals. A one-digit floor or unit number with no letter in
    front of it gets a zero: "#2-15" -> 02-15, "#B1-05" -> B1-05."""
    m = ONE_UNIT.fullmatch(text)
    if not m:
        return None, "UNPARSED"
    floor, letters, number = m["floor"], m["letters"], m["number"]
    floor = floor.zfill(2) if floor.isdigit() else floor
    number = letters + number if letters else number.zfill(2)
    return f"{floor}-{number}{m['suffix']}".upper(), "PRESENT"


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


# Each _take_ function reads one kind of part into `out` and returns the text
# that is left without it.

def _take_marked_unit(text, out):
    """Units marked by "#" or "unit", wherever they are."""
    marks = list(MARKED_UNIT.finditer(text))
    if not marks:
        return text
    out["unit_mentioned"] = True
    read = [m for m in marks if m["units"] or m["other"]]
    out["status"]["unit"] = "UNPARSED"
    if not read:
        out["notes"].append("UNIT_MARKER_UNREADABLE")        # a mark with nothing after it
    elif len(read) > 1:
        out["notes"].append("SEVERAL_UNITS")
    else:
        out["unit"], out["status"]["unit"] = _read_unit(read[0]["units"] or "")
        if out["status"]["unit"] == "UNPARSED":
            out["notes"].append("UNIT_RANGE_OR_LIST")
    return MARKED_UNIT.sub(" ", text)


def _take_postcode(text, out):
    """Six digits, but never the first word (the place of the house number).
    The digits are always taken out of the address text."""
    first_word_end = len(text) - len(text.lstrip()) + len(text.split(None, 1)[0]) if text.split() else 0
    codes = [m for m in POSTCODE.finditer(text) if m.start() >= first_word_end]
    if len(codes) == 1:
        out["postcode"], out["status"]["postcode"] = codes[0].group(1), "PRESENT"
    elif codes:
        out["status"]["postcode"] = "UNPARSED"
        out["notes"].append("SEVERAL_POSTCODES")
    for m in reversed(codes):
        text = text[:m.start()] + " " + text[m.end():]
    return text


def _take_unmarked_unit(text, out):
    """With no marked unit: a later comma piece that is only a unit, or only a
    list of units. A unit inside the first piece is not noticed (Part A 15)."""
    m = UNMARKED_UNIT.search(text)
    if out["unit_mentioned"] or not m or not text[:m.start()].strip(" ,"):
        return text
    out["unit_mentioned"] = True
    out["unit"], out["status"]["unit"] = _read_unit(m["units"])
    out["notes"].append("UNMARKED_UNIT_PIECE")
    return text[:m.start()] + text[m.end():]


def _take_end_words(piece, localities, designators):
    """A locality word at the end of the first piece, then a building word such
    as "Tower B", unless nothing would be left."""
    words = piece.split()
    if words and clean_part(words[-1]) in LOCALITY_LIST:
        localities.append(clean_part(words.pop()))
    tail = clean_part(" ".join(words[-2:]))
    if len(words) > 2 and tail and DESIGNATOR.fullmatch(tail):
        designators.append(tail)
        words = words[:-2]
    return " ".join(words)


def _read_later_pieces(pieces, out, localities, designators):
    """A later piece is a locality, a building word, or leftover text, which is
    kept but not compared."""
    for piece in pieces:
        cleaned = clean_part(piece)
        if cleaned in LOCALITY_LIST:
            localities.append(cleaned)
        elif cleaned and DESIGNATOR.fullmatch(cleaned):
            designators.append(cleaned)
        else:
            out["leftover"].append(piece)
            if piece[:1].isdigit():
                out["notes"].append("LEFTOVER_STARTS_WITH_NUMBER")       # e.g. "401 & 403"


def _keep_one(part, found, out):
    """One value is PRESENT; two different ones make the part UNPARSED."""
    if len(set(found)) == 1:
        out[part], out["status"][part] = found[0], "PRESENT"
    elif found:
        out["status"][part] = "UNPARSED"
        out["notes"].append(f"SEVERAL_{part.upper()}S")


def _read_house_and_street(piece, out, extra_swaps):
    """The house number is the first word if it starts with a digit, or the word
    after "Blk" or "Block". The street is everything after it."""
    prefix = HDB_PREFIX.match(piece)
    if prefix:
        piece = piece[prefix.end():]
        out["notes"].append("HDB_BLOCK_PREFIX")
    several = SEVERAL_HOUSES.match(piece)
    if several:
        house, street = None, piece[several.end():]          # the street starts after the last number
    elif piece[:1].isdigit():
        house, _, street = piece.partition(" ")
    else:
        house, street = "", piece
        if piece:
            out["notes"].append("NO_HOUSE_NUMBER")
    if house and ONE_HOUSE.fullmatch(house):
        out["house_number"], out["status"]["house_number"] = house.lower(), "PRESENT"
    elif house != "":
        out["status"]["house_number"] = "UNPARSED"           # "10-12", "3 - 5", "12AB"
        out["notes"].append("HOUSE_NUMBER_UNPARSED")
    street = clean_part(street, extra_swaps)                 # extra swaps: street only
    if street:
        out["street"], out["status"]["street"] = street, "PRESENT"


def parse_address(raw, country="SG", extra_swaps=False):
    """Read the parts of one address string, in the order of Part A 7.2.

    Returns a dict with every part, its status (PRESENT, MISSING or UNPARSED),
    the cleaned address (house number + street + designator), the shape (comma /
    no_comma) and notes. The country is always Singapore (Part A 7.2).
    """
    out = _empty_address(raw, country)
    if raw is None or not raw.strip():
        return out
    text = _collapse(unicodedata.normalize("NFC", raw))
    text = _take_marked_unit(text, out)
    text = _take_postcode(text, out)
    text = _take_unmarked_unit(text, out)

    pieces = [p.strip() for p in text.split(",") if p.strip()]
    if not pieces:
        return out
    out["shape"] = "comma" if len(pieces) > 1 else "no_comma"
    localities, designators = [], []
    first = _take_end_words(pieces[0], localities, designators)
    _read_later_pieces(pieces[1:], out, localities, designators)
    _keep_one("locality", localities, out)
    _keep_one("designator", designators, out)
    _read_house_and_street(first, out, extra_swaps)

    if out["status"]["house_number"] == "PRESENT" and out["status"]["street"] == "PRESENT":
        out["cleaned_address"] = " ".join(
            p for p in (out["house_number"], out["street"], out["designator"]) if p)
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


def clean_phone(raw):
    """Convert to E.164 when the pinned validator accepts it. A number with no
    country code is read as a Singapore number (Part A 7.2)."""
    out = {"raw": raw, "key": None, "extension": None, "status": "MISSING",
           "version": VERSIONS["phone_validator"]}
    if raw is None or not str(raw).strip():
        return out
    text = PHONE_SEPARATORS.sub("", str(raw).strip())
    has_code = text.startswith("+") or text.startswith("00")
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
