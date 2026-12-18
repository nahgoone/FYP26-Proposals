"""Producer settings."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ProducerSettings:
    # The country of every batch (the supervisor's decision: a producer
    # setting, Singapore only). None writes no country.
    country: str | None = "SG"
    # Version label written into every batch's extensions.
    version: str = "wp6-producer/1"
    # Language of the searches.
    language: str = "en"
    # Check every batch with the shared batch model before returning it.
    validate: bool = True
