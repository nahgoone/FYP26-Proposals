"""Reading one record of a batch into a clean record (Part A 6 and 7).

The raw record is kept unchanged under "raw"; everything else is a cleaned
copy. The batch itself is never edited (Part A 7.1).
"""

from src.resolution.staged.categories import map_categories
from src.resolution.staged.cleaning import (clean_coordinates, clean_name, clean_phone,
                                            clean_url, country_of, parse_address)
from src.resolution.staged.policy import DEFAULT_POLICY


def clean_observation(obs, domain, batch_id, policy=DEFAULT_POLICY, declared_country=None):
    """One record (a plain dict in the shared batch format) -> clean record."""
    country = country_of(obs.get("address"), obs.get("phone"), policy, declared_country)
    point, point_error = clean_coordinates(obs.get("coordinates"))
    return {
        "ref": {"batch_id": batch_id, "observation_id": obs["observation_id"]},
        "domain": domain,
        "provider_id": obs["provider_id"],
        "provider_record_id": obs.get("provider_record_id"),
        "rank": obs.get("rank"),
        "observed_at": obs.get("observed_at"),
        "country": country,
        "name": clean_name(obs.get("name")),
        "address": parse_address(obs.get("address"), country, policy.street_word_swaps),
        "point": point,
        "point_error": point_error,
        "phone": clean_phone(obs.get("phone"), country),
        "url": clean_url(obs.get("url")),
        "categories": map_categories(obs["provider_id"], obs.get("categories")),
        "raw": obs,
    }


class RecordCleaner:
    """Cleans every record of one batch with one policy."""

    def __init__(self, policy=DEFAULT_POLICY):
        self.policy = policy

    def declared_country(self, batch):
        """The country the producer wrote into the batch, if the policy uses it."""
        if self.policy.country_source != "producer":
            return None
        return (batch.get("extensions") or {}).get("country")

    def clean(self, obs, batch):
        return clean_observation(obs, batch["query_context"]["domain"], batch["batch_id"],
                                 self.policy, self.declared_country(batch))
