"""uv run python -m src.producer <saved captures folder> <new output folder> [--country SG]"""

import argparse
import json
from pathlib import Path

from .builder import build_batches, write_batches
from .settings import ProducerSettings


def main() -> int:
    parser = argparse.ArgumentParser(description="Saved MetaRec tool outputs -> POIObservationBatchV1 batches.")
    parser.add_argument("captures", type=Path, help="folder of saved capture folders (one per run)")
    parser.add_argument("out", type=Path, help="new folder for batches/ and producer_report.json")
    parser.add_argument("--country", default=ProducerSettings.country,
                        help="country written into every batch (default SG); 'none' writes none")
    args = parser.parse_args()
    country = None if args.country.lower() == "none" else args.country
    batches, report = build_batches(args.captures, ProducerSettings(country=country))
    write_batches(batches, report, args.out)
    print(json.dumps({k: v for k, v in report.items() if k != "per_batch"}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
