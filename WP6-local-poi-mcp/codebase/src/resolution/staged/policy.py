"""The matching policy: every distance, version label and on/off switch.

Match Guide Part A 9.3 (rules that are switched off) and 9.5 (one set of
distances). Every number comes from Part B, B.2 (setting T3_TEST_ONLY); none
is tuned yet. Switching a part off is one field here; removing a part means
deleting its class and the one place that reads its field.
"""

from dataclasses import dataclass, fields, replace

# ---- Distances and limits (Part B, B.2: T3_TEST_ONLY) ----------------------
SEARCH_RADIUS_M = 1000.0   # location search B1 looks this far
ACCEPT_RADIUS_M = 100.0    # CLOSE means at most this far (P0 needs CLOSE)
CONFLICT_RADIUS_M = 2000.0 # FAR means beyond this (X1 rules out)
MAX_CANDIDATES = 100       # each search keeps at most this many (asks for +1)

# Larger distances for large places (Part A 9.3; Part B, B.2 T4). Off unless
# the policy switches it on.
T4_ACCEPT_RADIUS_M = 300.0
T4_CONFLICT_RADIUS_M = 3000.0
T4_LARGE_PLACE_LABELS = frozenset({
    "THEME_PARK", "ZOO", "PARK", "GARDEN", "NATURE_RESERVE",
    "WATER_PARK", "BEACH", "UNIVERSITY", "COLLEGE",
})

# ---- Versions (Part B, B.2; Part A 7.1 asks every cleaned value to carry one)
VERSIONS = {
    "normalization": "normalization-dev-03",
    "address_parser": "address-sg-dev-02",
    "taxonomy": "taxonomy-dev-01",
    "identity_policy": "identity-dev-04",
    "phone_validator": "sg-phone-regex-1",
}

# ---- Earth radius for haversine (Part A 8.6; Part B, B.2) -----------------
EARTH_RADIUS_M = 6_371_000.0


@dataclass(frozen=True)
class MatchPolicy:
    """Which parts of Part A are on. The defaults are the adopted rules:
    Part A as written, plus the X2 relaxation adopted by the supervisor, the
    country taken from the producer's setting, and R2 on (it only acts on a
    record with no listing ID, which the shared batch format does not allow
    today). `MatchPolicy.as_written()` gives Part A exactly as written."""

    name: str = "default"
    config_label: str = "T3_TEST_ONLY"

    # Part A 7.2, where the country comes from:
    #   "producer" = the country the producer wrote into the batch
    #                (extensions.country, e.g. "SG"); a batch without it is
    #                treated as unknown (the supervisor's decision).
    #   "record"   = only from the record itself ("Singapore" read as the
    #                locality, or a +65 phone). Never from the search text.
    #   "unknown"  = Part A's written default: no country.
    country_source: str = "producer"

    # Part A 8.2, records from the same batch: "all" = a record sees what
    # earlier records of the same batch created (proposed default);
    # "exact_id_only" = it sees only their listing IDs (variant).
    same_batch_visibility: str = "all"

    # R2 (Part A 8.1, 9.5): recognise a returning record with no listing ID by
    # a backup key. On, but it can only act once records without an ID are
    # allowed into a batch.
    r2_fallback_key: bool = True

    # X2 relaxation (Part A 9.4, adopted by the supervisor): a DIFFERENT name
    # at an agreeing address (address state EXACT_NORMALIZED or
    # COMPONENT_AGREEMENT, the same agreement P0 uses) also rules a candidate
    # out. Rule-outs made only by this switch are labelled X2_SAME_ADDRESS.
    x2_same_address: bool = True

    # Switched-off rules (Part A 9.3), coded so they can be tested one at a time.
    p2_one_location: bool = False      # P2: same name + one kind of location evidence
    t2_phone_rule: bool = False        # P3 as Part B's test setting T2: same name + same phone
    t4_large_places: bool = False      # larger distances for large places
    possible_duplicate_rule: bool = False   # Part A 9.4 draft, not agreed

    # Tested relaxations, not adopted (all off): more street-word swaps;
    # names compared without filler words; names compared without a branch tag.
    street_word_swaps: bool = False
    name_filler_words: bool = False
    name_branch_tag: bool = False

    # The audit record keeps distances in metres only once agreed with storage
    # (Part A 11.4). The full decision record always has them.
    audit_keeps_distances: bool = False

    def __post_init__(self):
        if self.country_source not in {"unknown", "record", "producer"}:
            raise ValueError("country_source must be 'unknown', 'record' or 'producer'")
        if self.same_batch_visibility not in {"all", "exact_id_only"}:
            raise ValueError("same_batch_visibility must be 'all' or 'exact_id_only'")

    @classmethod
    def as_written(cls, **changes):
        """Part A exactly as written (the first test run's main settings):
        country from the record, X2 as written, R2 off."""
        base = cls(name="main", country_source="record", x2_same_address=False,
                   r2_fallback_key=False)
        return replace(base, **changes)

    def switches(self):
        """Every on/off field and its value, for the decision record."""
        return {f.name: getattr(self, f.name) for f in fields(self)
                if isinstance(getattr(self, f.name), bool)}


DEFAULT_POLICY = MatchPolicy()
