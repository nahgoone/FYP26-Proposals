"""Category mapping and comparison.

Follows Match Guide Part A, Section 7.3 exactly: three Google/Yelp words,
7 OSM hotel pairs, 26 OSM attraction pairs. Anything else is UNMAPPED and
the original word is kept. A label is never guessed.
"""

from src.resolution.staged.policy import VERSIONS

# ---- The mapping register (Part A 7.3 tables) ----------------------------
GOOGLE_WORDS = {"Hotel": "HOTEL", "Restaurant": "RESTAURANT", "Cafe": "CAFE"}
YELP_WORDS = {"Restaurants": "RESTAURANT", "Cafes": "CAFE"}

OSM_PAIRS = {
    # hotel tool (key always tourism)
    "tourism=hotel": "HOTEL", "tourism=guest_house": "GUEST_HOUSE",
    "tourism=hostel": "HOSTEL", "tourism=motel": "MOTEL",
    "tourism=apartment": "APARTMENT_LODGING", "tourism=chalet": "CHALET",
    "tourism=resort": "RESORT",
    # attraction tool
    "tourism=attraction": "ATTRACTION",          # the group itself (broad label)
    "tourism=museum": "MUSEUM", "tourism=gallery": "GALLERY",
    "tourism=theme_park": "THEME_PARK", "tourism=zoo": "ZOO",
    "tourism=aquarium": "AQUARIUM", "tourism=viewpoint": "VIEWPOINT",
    "tourism=artwork": "ARTWORK",
    "historic=castle": "CASTLE", "historic=fort": "FORT",
    "historic=monument": "MONUMENT", "historic=memorial": "MEMORIAL",
    "historic=ruins": "RUINS", "historic=archaeological_site": "ARCHAEOLOGICAL_SITE",
    "leisure=park": "PARK", "leisure=garden": "GARDEN",
    "leisure=nature_reserve": "NATURE_RESERVE", "leisure=water_park": "WATER_PARK",
    "natural=beach": "BEACH", "natural=peak": "PEAK",
    "natural=waterfall": "WATERFALL", "natural=cave_entrance": "CAVE_ENTRANCE",
    "man_made=tower": "TOWER", "man_made=lighthouse": "LIGHTHOUSE",
    "amenity=university": "UNIVERSITY", "amenity=college": "COLLEGE",
}

# Which table reads which provider's words (Part A 6.1, 7.3: provider
# differences are handled only when fields are read; decision rules never
# name a provider).
TABLE_FOR_PROVIDER = {
    "serpapi-google-maps": GOOGLE_WORDS,
    "serpapi-yelp": YELP_WORDS,
    "openstreetmap": OSM_PAIRS,
}

# ---- The groups (Part A 7.3 "Our labels sit in groups") -------------------
PARENT = {
    "LODGING": None, "FOOD": None, "ATTRACTION": None,
    "HISTORIC_SITE": "ATTRACTION", "CAMPUS": "ATTRACTION",
}
for _label in ("HOTEL", "GUEST_HOUSE", "HOSTEL", "MOTEL", "APARTMENT_LODGING", "CHALET", "RESORT"):
    PARENT[_label] = "LODGING"
for _label in ("RESTAURANT", "CAFE"):
    PARENT[_label] = "FOOD"
for _label in ("MUSEUM", "GALLERY", "THEME_PARK", "ZOO", "AQUARIUM", "VIEWPOINT", "ARTWORK",
               "PARK", "GARDEN", "NATURE_RESERVE", "WATER_PARK", "BEACH", "PEAK",
               "WATERFALL", "CAVE_ENTRANCE", "TOWER", "LIGHTHOUSE"):
    PARENT[_label] = "ATTRACTION"
for _label in ("CASTLE", "FORT", "MONUMENT", "MEMORIAL", "RUINS", "ARCHAEOLOGICAL_SITE"):
    PARENT[_label] = "HISTORIC_SITE"
for _label in ("UNIVERSITY", "COLLEGE"):
    PARENT[_label] = "CAMPUS"


def group_path(label):
    """HOTEL -> ["LODGING"]; FORT -> ["HISTORIC_SITE", "ATTRACTION"]."""
    path, current = [], PARENT.get(label)
    while current is not None:
        path.append(current)
        current = PARENT.get(current)
    return path


def map_categories(provider_id, raw_categories):
    """Turn a record's raw category words into entries. The raw word is kept
    on every entry; the label is UNMAPPED when the word is not in the table."""
    table = TABLE_FOR_PROVIDER.get(provider_id, {})
    entries, seen = [], set()
    for raw in raw_categories or []:
        word = raw.get("title") if isinstance(raw, dict) else raw   # Yelp objects
        if not isinstance(word, str) or not word.strip() or word in seen:
            continue
        seen.add(word)
        raw_key, raw_word = (word.split("=", 1) if "=" in word else (None, word))
        label = table.get(word, "UNMAPPED")
        entries.append({
            "raw": word, "raw_key": raw_key, "raw_word": raw_word,
            "label": label,
            "group_path": group_path(label) if label != "UNMAPPED" else [],
            "mapping_version": VERSIONS["taxonomy"],
        })
    return entries


def _compare_labels(a, b):
    """Two mapped labels -> EXACT_CATEGORY, COMPATIBLE or UNDETERMINED."""
    if a == b:
        return "EXACT_CATEGORY"
    if a in group_path(b) or b in group_path(a):          # broad vs specific, any depth
        return "COMPATIBLE"
    if PARENT.get(a) is not None and PARENT.get(a) == PARENT.get(b):  # same direct group
        return "COMPATIBLE"
    return "UNDETERMINED"


RANK = ["EXACT_CATEGORY", "COMPATIBLE", "UNDETERMINED", "UNMAPPED", "MISSING"]


def compare_categories(entries_a, entries_b):
    """Compare every label on one side with every label on the other and keep
    the best result, in Part A's order: EXACT_CATEGORY, COMPATIBLE,
    UNDETERMINED, UNMAPPED, MISSING. INCOMPATIBLE never appears in v1."""
    if not entries_a or not entries_b:
        return {"state": "MISSING", "pair": None}
    best = None
    for ea in entries_a:
        for eb in entries_b:
            if ea["label"] == "UNMAPPED" or eb["label"] == "UNMAPPED":
                state = "UNMAPPED"
            else:
                state = _compare_labels(ea["label"], eb["label"])
            if best is None or RANK.index(state) < RANK.index(best[0]):
                best = (state, (ea["raw"], eb["raw"]))
    return {"state": best[0], "pair": best[1]}
