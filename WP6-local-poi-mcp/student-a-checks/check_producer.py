"""Checks for the fixture producer (src/producer), on invented saved captures.

Builds two invented capture folders in a temporary folder (deleted at the end),
runs the producer, and checks the mapping rules: listing IDs per provider,
skipped items, empty points, never-stored fields, failed searches, the country
setting, and that every batch passes the shared batch model.
No network. Run from the repository root: python student-a-checks/check_producer.py
"""
import json
import sys
import tempfile
from pathlib import Path

import harness  # noqa: F401  (puts codebase/ on the import path)
from src.models.contracts import POIObservationBatchV1
from src.producer import ProducerError, ProducerSettings, build_batch, build_batches, write_batches
from src.producer.builder import safe_name

ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


T = "2026-12-18T01:00:00Z"
GOOGLE = [
    {"place_id": "g-place-1", "title": "Example Noodle House", "address": "1 Example Street, Singapore 100001",
     "gps_coordinates": {"latitude": 1.3, "longitude": 103.8}, "type": "Noodle shop", "phone": "+65 6000 0001",
     "website": "https://noodles.example.sg/", "rating": 4.5, "reviews": 120,
     "user_reviews": ["never stored"], "snippet": "never stored", "price": "$$"},
    {"title": "No ID Cafe", "address": "2 Example Street"},                         # no place_id -> skipped
    {"place_id": "g-place-3", "title": "Example Bakery", "gps_coordinates": {}},     # empty point -> null
]
YELP = [
    {"place_ids": ["ENC0DED-ID-1", "example-noodle-house-singapore"], "title": "Example Noodle House",
     "link": "https://www.yelp.com/biz/example-noodle-house-singapore", "categories": [{"title": "Noodles"}],
     "address": "1 Example St, Singapore 100001", "gps_coordinates": {"latitude": 1.30001, "longitude": 103.80001},
     "rating": 4, "reviews": 9},
    {"place_ids": ["only-one-item"], "title": "Odd Listing", "link": "https://www.yelp.com/biz/only-one-item"},
]
OSM = [
    {"title": "Example Lodge", "link": "https://www.openstreetmap.org/way/123", "tourism": "hotel",
     "osm_tag": "tourism", "osm_category": "hotel", "gps_coordinates": {"latitude": 1.31, "longitude": 103.81},
     "searched_location": "Example Town", "search_radius_meters": 1000},
]


def capture(rnd, label, domain, tool, output=None, error=None, location="Example Town"):
    return {"round": rnd, "label": label, "domain": domain, "tool": tool, "input": {"location": location},
            "success": error is None, "output": output, "error": error, "captured_at_end": T,
            "source_commit": "0000000"}


def save_folder(root, name, records):
    folder = root / name
    folder.mkdir()
    files = []
    for i, rec in enumerate(records):
        f = f"{i:02d}_{rec['label']}.json"
        (folder / f).write_text(json.dumps(rec), encoding="utf-8")
        files.append({"file": f})
    (folder / "manifest.json").write_text(json.dumps({"files": files}), encoding="utf-8")


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp) / "captures"
    root.mkdir()
    save_folder(root, "run1", [
        capture(1, "gmap_noodles_example-town", "restaurant", "gmap.search", GOOGLE),
        capture(1, "yelp_noodles_example-town", "restaurant", "yelp.search", YELP),
        capture(1, "osm_hotels_example-town", "hotel", "osm.hotel.discover", error="Read timed out (secret detail)"),
    ])
    save_folder(root, "run2", [
        capture(1, "osm_hotels_example-town", "hotel", "osm.hotel.discover", OSM),       # a later retry works
        capture(1, "gmap_hotels_example-town", "hotel", "gmap.hotel.search", error="HTTP 502 Bad Gateway"),
    ])
    batches, report = build_batches(root)
    by_id = {b["batch_id"]: b for b in batches}
    check("one batch per request", sorted(by_id), ["wp6pilot-r1-hotel-hotels_example-town",
                                                   "wp6pilot-r1-restaurant-noodles_example-town"])
    food = by_id["wp6pilot-r1-restaurant-noodles_example-town"]
    hotel = by_id["wp6pilot-r1-hotel-hotels_example-town"]
    obs = {o["observation_id"]: o for o in food["observations"]}
    check("Google and Yelp in the same batch", sorted(obs), ["gmap.search:01", "gmap.search:03", "yelp.search:01"])
    check("Google ID", obs["gmap.search:01"]["provider_record_id"], "g-place-1")
    check("Yelp ID is the encoded one, not the slug", obs["yelp.search:01"]["provider_record_id"], "ENC0DED-ID-1")
    check("Yelp slug kept in extensions", obs["yelp.search:01"]["extensions"]["yelp_slug"],
          "example-noodle-house-singapore")
    check("Yelp listing link is not the website", obs["yelp.search:01"]["url"], None)
    check("Yelp's own address kept", obs["yelp.search:01"]["address"], "1 Example St, Singapore 100001")
    check("empty point is null, never (0, 0)", obs["gmap.search:03"]["coordinates"], None)
    check("rank kept from the tool call", obs["gmap.search:03"]["rank"], 3)
    check("never-stored fields are gone",
          any(k in json.dumps(food) for k in ("never stored", "user_reviews", "snippet")), False)
    check("price level always empty, price text kept", (obs["gmap.search:01"]["price_level"],
                                                        obs["gmap.search:01"]["extensions"]["price"]), (None, "$$"))
    check("retention: Google and Yelp project-use", {o["retention_class"] for o in food["observations"]},
          {"project-use"})
    check("skipped items are reported", len(report["skipped"]), 2)
    o = hotel["observations"][0]
    check("OpenStreetMap ID", o["provider_record_id"], "way/123")
    check("OpenStreetMap categories as key=value", o["categories"], ["tourism=hotel"])
    check("OpenStreetMap retention", o["retention_class"], "permanent")
    check("search area kept out of the address", (o["address"], o["extensions"]["search_context"]["searched_location"]),
          (None, "Example Town"))
    check("a later retry that works is used", hotel["extensions"]["source_runs"][1]["attempt_count"], 2)
    err = hotel["provider_errors"]
    check("a search that never worked becomes a provider error",
          [(e["provider_id"], e["code"]) for e in err], [("serpapi-google-maps", "UPSTREAM_502")])
    check("the raw error message is never copied", "Bad Gateway" in json.dumps(hotel) or "secret" in json.dumps(hotel),
          False)
    check("country setting, default SG", {b["extensions"]["country"] for b in batches}, {"SG"})
    check("every batch passes the shared batch model",
          all(POIObservationBatchV1.model_validate(b) is not None for b in batches), True)
    no_country, _ = build_batches(root, ProducerSettings(country=None))
    check("country can be left out", any("country" in b["extensions"] for b in no_country), False)
    again, _ = build_batches(root)
    check("the same captures give the same batches", again, batches)
    one, _ = build_batch([capture(1, "gmap_noodles_example-town", "restaurant", "gmap.search", GOOGLE),
                          capture(1, "yelp_noodles_example-town", "restaurant", "yelp.search", YELP)])
    check("one request built directly gives the same observations", one["observations"], food["observations"])
    try:
        build_batch([capture(1, "gmap_noodles_example-town", "restaurant", "gmap.search", GOOGLE),
                     capture(1, "osm_hotels_example-town", "hotel", "osm.hotel.discover", OSM)])
        check("two requests given as one are refused", "accepted", "refused")
    except ProducerError:
        check("two requests given as one are refused", "refused", "refused")
    out = Path(tmp) / "out"
    write_batches(batches, report, out)
    check("files written", sorted(p.name for p in (out / "batches").iterdir()),
          [b["batch_id"] + ".json" for b in sorted(batches, key=lambda b: b["batch_id"])])
    try:
        write_batches(batches, report, out)
        check("an existing output folder is never overwritten", "overwritten", "refused")
    except FileExistsError:
        check("an existing output folder is never overwritten", "refused", "refused")
    for bad in ("../x.json", "a/b.json", "a b.json"):
        try:
            safe_name(bad, "file name")
            check(f"unsafe name refused: {bad}", "accepted", "refused")
        except ProducerError:
            check(f"unsafe name refused: {bad}", "refused", "refused")

print(f"Producer checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
