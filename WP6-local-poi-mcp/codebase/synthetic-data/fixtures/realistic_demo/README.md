# Realistic Singapore demo (fictional data)

Generated using `configs/demo.json`, generator version synthetic/2 and the
current WP6 producer mappers. All 10 underlying places are fictional.

On a fresh schema-v2 database, use the four unique files in
`ingestion_sequence.json` order, then replay the first file.

| Batch | Source and purpose | Observed decisions from a fresh database |
| --- | --- | --- |
| 1 | Google Maps: load 10 distinct places | 10 new |
| 2 | Yelp: different provider views | 7 match, 3 ambiguous |
| 3 | Google Maps: repeated identities (some refreshed data) | 10 exact provider ID |
| 4 | Yelp: repeated identities | 10 exact provider ID |
| Replay | Same bytes and batch ID as batch 1 | Original receipt, no writes |

The first two places share the name Tembusu Kopi & Toast but are different
branches. Cedar Claypot Kitchen lacks its unit in the Yelp view; Saffron Trail
Kitchen lacks both address and coordinates; Nanyang Hearth Cafe has a conflicting
house number. The three Yelp views consequently remain unresolved when the
current staged resolver sees them in this order.

The verified final counts are 13 POIs (10 normal and 3 unresolved),
20 source records, 40 observations, 40 decisions, 40 audit rows,
40 match-index rows, and 4 receipts. Exact source-ID matches on the next round
can reuse an unresolved POI; they do not by themselves prove a cross-provider
match. The independent ground truth is still 10 places.

These outcomes were observed with the actual staged resolver and schema v2,
using the fixed fixture clock of 18 December 2026 at 02:00 UTC. They are not
hard-coded frontend responses, and may change after resolver-policy edits or
if the database already contains other observations.

Regenerate into a different directory from `codebase/`:

```sh
uv run python synthetic-data/generate_synthetic.py --config synthetic-data/configs/demo.json --output synthetic-data/generated/demo_001
```
