"""Checks for the fixture producer (src/producer), on invented saved captures.

Builds two invented capture folders in a temporary folder (deleted at the end),
runs the producer, and checks the mapping rules: listing IDs per provider,
skipped items, empty and impossible points (BT03), wrong ratings and review
counts (BT20), field_presence (BT15), the batch IDs (BT17), never-stored fields,
failed searches, the country setting, and that every batch passes the shared
batch model.
No network. Run from the repository root: python student-a-checks/check_producer.py
"""
import copy
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import harness  # noqa: F401  (puts codebase/ on the import path)
from src.db.connection import db_connection, initialize_database
from src.ingestion import ingest_batch
from src.models.contracts import POIObservationBatchV1
from src.producer import ProducerError, ProducerSettings, build_batch, build_batches, write_batches
from src.producer.builder import safe_name
from src.producer.mappers import MAPPERS
from src.resolution.staged import StagedResolver

ok = fail = 0


def check(label, got, want):
    global ok, fail
    if got == want:
        ok += 1
    else:
        fail += 1
        print(f"FAIL {label}: got {got!r}, want {want!r}")


T = "2026-12-18T01:00:00Z"
NOW = datetime(2026, 12, 20, tzinfo=timezone.utc)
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


def capture(rnd, label, domain, tool, output=None, error=None, location="Example Town", at=T):
    return {"round": rnd, "label": label, "domain": domain, "tool": tool, "input": {"location": location},
            "success": error is None, "output": output, "error": error, "captured_at_end": at,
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
    by_domain = {b["query_context"]["domain"]: b for b in batches}
    check("one batch per request", (len(batches), sorted(by_domain)), (2, ["hotel", "restaurant"]))
    food, hotel = by_domain["restaurant"], by_domain["hotel"]
    check("batch ID: the time and a fingerprint, nothing else",
          [bool(re.fullmatch(r"wp6-20261218T010000Z-[0-9a-f]{12}", b["batch_id"])) for b in batches], [True, True])
    check("request ID: the same, with its own name",
          [b["request_id"] == b["batch_id"].replace("wp6-", "wp6-request-", 1) for b in batches], [True, True])
    check("the report says which searches a batch holds",
          {r["batch_id"]: (r["round"], r["domain"], r["searches"]) for r in report["per_batch"]}[food["batch_id"]],
          (1, "restaurant", ["gmap_noodles_example-town", "yelp_noodles_example-town"]))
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
    check("price signs become a level, price text and rules version kept",
          (obs["gmap.search:01"]["price_level"], obs["gmap.search:01"]["extensions"]["price"],
           obs["gmap.search:01"]["extensions"]["price_level_rules"]), (2, "$$", "price-level-dev-01"))
    check("no price: no level and no rules version",
          (obs["gmap.search:03"]["price_level"], "price_level_rules" in obs["gmap.search:03"]["extensions"]), (None, False))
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
    check("the same results from another folder give the same batch ID", one["batch_id"], food["batch_id"])
    NOODLES = (1, "gmap_noodles_example-town", "restaurant", "gmap.search")
    monday, tuesday = (build_batch([capture(*NOODLES, GOOGLE, at=at)])[0]
                       for at in (T, "2026-12-19T01:00:00Z"))
    check("BT17 the same search on another day: another batch ID", monday["batch_id"] != tuesday["batch_id"], True)
    other = copy.deepcopy(GOOGLE)
    other[0]["rating"] = 4.4
    check("other results at the same time: another batch ID",
          build_batch([capture(*NOODLES, other)])[0]["batch_id"] != monday["batch_id"], True)
    check("the time in the ID is UTC", build_batch([capture(*NOODLES, GOOGLE, at="2026-12-18T09:00:00+08:00")])[0][
        "batch_id"].split("-")[1], "20261218T010000Z")
    db = Path(tmp) / "days.sqlite3"
    with db_connection(db) as connection:
        initialize_database(connection)
    check("BT17 both days are saved, and the same batch again is a replay",
          [(r.status, r.idempotent_replay) for r in (ingest_batch(b, db, resolver=StagedResolver(), now=NOW)
                                                     for b in (monday, tuesday, monday))],
          [("committed", False), ("committed", False), ("committed", True)])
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

# ---------- one odd record: what is dropped, and what is kept (Part A 5.3) ----------
GOOD = {"place_id": "g-1", "title": "Example Cafe", "gps_coordinates": {"latitude": 1.3, "longitude": 103.8},
        "rating": 4.5, "reviews": 120}
google, yelp, osm = MAPPERS["gmap.search"], MAPPERS["yelp.search"], MAPPERS["osm.hotel.discover"]
batch, report = build_batch([capture(1, "gmap_x_y", "restaurant", "gmap.search", [
    GOOD, {**GOOD, "title": " "}, {**GOOD, "gps_coordinates": {"latitude": 200, "longitude": 103.8}}])])
check("BT03 only the good record is sent", [o["rank"] for o in batch["observations"]], [1])
check("BT03 the other two are reported with the reason", [s.split(": ")[1] for s in report["skipped"]],
      ["item without a name", "item with an impossible map point"])
for point in ({"latitude": -91, "longitude": 103.8}, {"latitude": 1.3, "longitude": 181},
              {"latitude": "1.3", "longitude": "103.8"}, {"latitude": 1.3}, {"latitude": True, "longitude": 103.8},
              {"latitude": float("nan"), "longitude": 103.8}, "1.3,103.8"):
    check(f"impossible point {point}: dropped", google.map({**GOOD, "gps_coordinates": point}),
          (None, "item with an impossible map point"))
for point in (None, {}, "", {"latitude": None, "longitude": None}):
    check(f"missing point {point!r}: kept", google.map({**GOOD, "gps_coordinates": point})[0][0]["coordinates"], None)
check("a point on the edge of the globe is allowed",
      google.map({**GOOD, "gps_coordinates": {"latitude": 90, "longitude": -180}})[0][0]["coordinates"],
      {"latitude": 90.0, "longitude": -180.0})
yelp_item = {**YELP[0], "gps_coordinates": {"latitude": 1.3, "longitude": 999}}
osm_item = {**OSM[0], "gps_coordinates": {"latitude": 999, "longitude": 103.8}}
check("the same for Yelp and OpenStreetMap", (yelp.map(yelp_item)[1], osm.map(osm_item)[1]),
      ("item with an impossible map point",) * 2)
for rating, want, kept in ((7, None, 7), (-1, None, -1), ("4.5", None, "4.5"), (True, None, True), (float("nan"), None, "nan"),
                           (0, 0.0, None), (5, 5.0, None), (None, None, None)):
    fields, ext = google.map({**GOOD, "rating": rating})[0]
    check(f"BT20 rating {rating!r}", (fields["rating"], ext.get("rating_original")), (want, kept))
for count, want, kept in ((1.5, None, 1.5), (-3, None, -3), ("120", None, "120"), (0, 0, None), (None, None, None)):
    fields, ext = google.map({**GOOD, "reviews": count})[0]
    check(f"review count {count!r}", (fields["reviews_count"], ext.get("reviews_count_original")), (want, kept))
hotel = MAPPERS["gmap.hotel.search"]
for mapper, price, want in ((hotel, "$88", None), (hotel, "$135", None), (hotel, "$241", None), (hotel, "$1,455", None),
                            (hotel, "$$", 2), (hotel, "S$150", None), (hotel, None, None), (google, "$25", None),
                            (google, "$", 1), (google, " $$$ ", 3), (google, "$$$$", 4), (google, "$$$$$", None),
                            (google, "$10-20", None), (google, 25, None)):
    fields, ext = mapper.map({**GOOD, "price": price})[0]
    check(f"BT16 price {price!r}", (fields["price_level"], ext.get("price"), "price_level_rules" in ext),
          (want, price, price is not None))
check("hotel stars are never a rating", (osm.map({**OSM[0], "stars": 4})[0][0]["rating"],
                                         osm.map({**OSM[0], "stars": 4})[0][1]["stars"]), (None, 4))
batch, _ = build_batch([capture(1, "gmap_x_y", "restaurant", "gmap.search", [
    {**GOOD, "phone": "+65 6000 0001", "rating": 7}, {**GOOD, "place_id": "g-2"}])])
check("BT15 field_presence names every field with a value, and no other", [o["field_presence"] for o in batch["observations"]],
      [["name", "coordinates", "phone", "reviews_count"], ["name", "coordinates", "rating", "reviews_count"]])

print(f"Producer checks: {ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
