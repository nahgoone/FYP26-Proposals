"""The database view plus what earlier records of the same batch created.

Ingestion asks the resolver for the whole plan first and writes afterwards,
so the database does not yet hold anything from the current batch. Part A 8.2
("records from the same batch") lets a later record find what an earlier
record of the same batch created, for example the same new hotel from Google
and OpenStreetMap in one search. The overlay does this in memory, without any
write: the stored data comes from `base` (read-only), the batch's own places,
listings and newer listing versions from `added`.

With the policy's same_batch_visibility = "exact_id_only", the searches do not
see the batch's additions; only the listing-ID check does.
"""

from src.resolution.staged.lookups import BundleIndex, ReturningListing


class BatchOverlay:
    def __init__(self, base, policy):
        self.base = base
        self.policy = policy
        self.added = BundleIndex()
        self.extra_sources = {}   # stored poi_id -> source keys attached in this batch
        self.extra_domains = {}   # stored poi_id -> domains seen in this batch
        self.seen_again = {}      # source key -> its unchanged bundle with a newer seen_at
        self.operations = []      # what the batch did, in order (for storage)

    # ---- writing (inside the batch only) ---------------------------------------
    def new_place(self, poi_id, record, created_by, status="normal", possible_duplicate_of=None,
                  fallback_key=None):
        self.added.new_place(poi_id, record, created_by, status=status,
                             possible_duplicate_of=possible_duplicate_of, fallback_key=fallback_key)
        self.operations.append(("new_place", poi_id, record, created_by, status,
                                possible_duplicate_of, fallback_key))
        return poi_id

    def attach(self, record, poi_id, fallback_key=None):
        key = self.added.attach(record, poi_id, fallback_key)
        if poi_id not in self.added.places:          # a stored place gains a listing
            self.extra_sources.setdefault(poi_id, []).append(key)
            self.extra_domains.setdefault(poi_id, set()).add(record["domain"])
        self.operations.append(("attach", poi_id, record, fallback_key))
        return key

    def reuse(self, record, key):
        """R1 or R2: the same listing came back. Keep its place and status; if
        details changed, return the drift flags and keep a new version, unless
        the record is older than what we have (Part A 8.1, 8.5). Never moves
        the place."""
        before = self.source_current(key)
        poi_id = next(iter(self.source_owners(key)))
        back = ReturningListing(before, record, key)
        if back.replaced:
            self.added.add_version(key, poi_id, back.current)
            self.seen_again.pop(key, None)
            if before.get("emptied"):                # searchable again
                self.extra_sources.setdefault(poi_id, []).append(key)
        else:
            self.seen_again[key] = back.current
        if poi_id in self.added.places:
            self.added.places[poi_id]["domains"].add(record["domain"])
        else:
            self.extra_domains.setdefault(poi_id, set()).add(record["domain"])
        self.operations.append(("reuse", poi_id, record, key, back.flags))
        return back.flags

    # ---- reading ---------------------------------------------------------------
    def _searchable_added(self):
        return self.policy.same_batch_visibility == "all"

    def _merge(self, base_hits, added_hits):
        kept = [(p, b) for p, b in base_hits if b["source_key"] not in self.added.sources]
        return kept + (added_hits if self._searchable_added() else [])

    def source_owners(self, source_key):
        return self.base.source_owners(source_key) | self.added.source_owners(source_key)

    def source_current(self, source_key):
        return (self.seen_again.get(source_key) or self.added.source_current(source_key)
                or self.base.source_current(source_key))

    def fallback_key_sources(self, fallback_key):
        return self.base.fallback_key_sources(fallback_key) + self.added.fallback_key_sources(fallback_key)

    def bundles_near(self, point, radius_m):
        return self._merge(self.base.bundles_near(point, radius_m), self.added.bundles_near(point, radius_m))

    def bundles_by_name(self, exact_key, token_key):
        return self._merge(self.base.bundles_by_name(exact_key, token_key),
                           self.added.bundles_by_name(exact_key, token_key))

    def bundles_by_address(self, house_number, street):
        return self._merge(self.base.bundles_by_address(house_number, street),
                           self.added.bundles_by_address(house_number, street))

    def bundles_by_postcode(self, country, postcode):
        return self._merge(self.base.bundles_by_postcode(country, postcode),
                           self.added.bundles_by_postcode(country, postcode))

    def bundles_by_phone(self, phone_key):
        return self._merge(self.base.bundles_by_phone(phone_key), self.added.bundles_by_phone(phone_key))

    def bundles_by_website(self, website_key):
        return self._merge(self.base.bundles_by_website(website_key),
                           self.added.bundles_by_website(website_key))

    def place_bundles(self, poi_id):
        if poi_id in self.added.places:
            return self.added.place_bundles(poi_id)
        bundles = [self.added.source_current(b["source_key"]) or b for b in self.base.place_bundles(poi_id)]
        bundles += [self.added.source_current(k) for k in self.extra_sources.get(poi_id, [])]
        return bundles

    def place(self, poi_id):
        if poi_id in self.added.places:
            return self.added.places[poi_id]
        stored = self.base.place(poi_id)
        if stored is None or poi_id not in self.extra_domains:
            return stored
        return {**stored, "domains": set(stored["domains"]) | self.extra_domains[poi_id]}

    def places_by_alias(self, exact_key, token_key):
        return self.base.places_by_alias(exact_key, token_key)

    def alias_hit(self, poi_id, name):
        return self.base.alias_hit(poi_id, name)

    def is_verified_different(self, poi_id, provider_id, provider_record_id):
        return self.base.is_verified_different(poi_id, provider_id, provider_record_id)
