# Matching: the staged resolver

`src/resolution/staged/` decides, for each record in a batch, whether it is a
place already stored, a new place, or one we cannot be sure about. It follows
the Match Guide, Part A. It implements the existing interface
`resolve(batch, view)`, so ingestion calls it the same way it calls the
exact-ID resolver. It only reads; ingestion stays the only part that writes.

This folder was added on Student A's branch. It changes no existing file.

## How a record is decided

For each record, in batch order:

1. **Clean the fields:** name, address, phone, web address, point and
   categories (Part A 7).
2. **Known listing?** (Part A 8.1)
   - R0: the listing is owned by more than one place, so the batch stops.
   - R1: this exact listing is already stored, so the record goes to the same
     place. If its details changed, the record with the newest `observed_at`
     counts, not the one loaded last (`ReturningListing`, Part A 8.5). Details
     of an old record that is loaded late stay as history.
   - R2: a record with no listing ID has the same fallback key as one stored
     listing, and nothing speaks against it (`FallbackKeyRule`).
3. **Six searches**: location, name, address, postcode, phone and website
   (Part A 8.2 to 8.4). Each search keeps at most 100 places and notes when it
   was cut off.
4. **Compare** the record with every current source of each candidate place, one
   source at a time (Part A 8.5, 8.6). This gives evidence words such as
   `EXACT_NORMALIZED` or `CLOSE`. No score is made.
5. **Safeguards, accept rules and rule-outs** (Part A 9.1 to 9.4), then sort each
   candidate into a box: passes, ruled out, rival, or still possible.
6. **Decision rules R3 to R9, in fixed order** (Part A 9.5). The first rule
   that applies gives the outcome: match, new place, or not sure.

Records earlier in the same batch are visible to later ones (Part A 8.2).
Ingestion writes only after the whole plan is ready. Until then,
`BatchOverlay` keeps this batch's places in memory on top of the database
view.

## Files and classes

| File | Main classes / functions | Part A |
| --- | --- | --- |
| `policy.py` | `MatchPolicy` (every switch and the version label), distance settings | 9.3, 9.5 |
| `cleaning.py`, `categories.py` | cleaning functions (`parse_address` runs one small `_take_` or `_read_` function per address part), category comparison | 7 |
| `records.py` | `RecordCleaner`: a batch record becomes a clean record | 6, 7 |
| `known_listing.py` | `KnownListingCheck` (R0, R1, R2) | 8.1 |
| `fallback_key.py` | `fallback_key_of` (the five-part key), `FallbackKeyRule` (R2: one owner, no conflict, no unit problem) | 8.1 |
| `lookups.py` | `CandidateLookups` (the read-only lookups storage must offer), `BundleIndex` (an in-memory version), `ReturningListing` (what a known listing's next record changes) | 8.1, 8.2, 8.5 |
| `searches.py` | `Search` base class; `LocationSearch`, `NameSearch`, `AddressSearch`, `PostcodeSearch`, `PhoneSearch` and `WebsiteSearch`; `CandidateFinder` | 8.2 to 8.4 |
| `evidence.py` | `BundleComparer` and the field comparisons | 8.5, 8.6 |
| `safeguards.py` | `Safeguards` with `Designators` (G7), `KnownDisagreement` (G4), `UnitMustMatch` (G3) and `UnitNeeded` (G2) | 9.2 |
| `accept_rules.py` | `AcceptRules` with `StrictLocationRule` (P0, P1), `OneLocationRule` (P2) and `NameAndPhoneRule` (the phone rule) | 9.1, 9.3 |
| `rule_outs.py` | `RuleOuts` with `VerifiedDifferent` (X3), `FarApart` (X1) and `DifferentNameAndSpot` (X2) | 9.4 |
| `boxes.py` | `BoxSorter`, `PossibleDuplicateExcuse` | 9.4 |
| `decision_rules.py` | `DecisionRules` with `SearchCutOff` (R3), `NothingFound` (R4), `OneSafeWinner` (R5), `SeveralInTheRunning` (R6), `OneLeftButClashes` (R7), `OneLeftNotEnoughProof` (R8) and `AllRuledOut` (R9) | 9.5 |
| `decision.py` | the full decision record, the audit record and the match index entry | 10, 11.4 |
| `batch_overlay.py` | `BatchOverlay` | 8.2 |
| `ids.py` | `RandomIds` (default), `RepeatableIds` (the same place IDs on every run, for checks and evaluation) | — |
| `resolver.py` | `StagedResolver(policy, ids)`: `resolve()` returns a `ResolutionPlan`; `resolve_detailed()` returns every record's full decision | whole process |

Other safeguards:

- G1 is covered by address agreement.
- G5 holds because each source of a place is checked separately.
- G6 needs no code.
- G8 is the `NAME_CONTAINMENT` flag in `evidence.py`.

To switch a part off, change its setting in `MatchPolicy`. To remove a check,
take its class out of the list its group runs. For example,
`Safeguards(policy, checks=(Designators, KnownDisagreement))` drops G3.

## What is on and off by default (`DEFAULT_POLICY`)

| Part | Default | Why |
| --- | --- | --- |
| P0, P1, G1 to G8, X1 to X3, boxes, R0 to R9 | on | Part A as written |
| X2 relaxation: a different name at the same address rules a candidate out | on | adopted by the supervisor |
| R2 fallback key for a record with no listing ID | on: the key is saved for every record with a name and a map point | It cannot join anything yet: the shared format requires a listing ID today, and the producer leaves out an item without one. |
| P2: accept with only one kind of location evidence (candidate rule A) | off | Part A 9.3 |
| Name-and-phone accept rule; larger distances for large places | off | Part A 9.3 |
| Possible-duplicate rule | off | draft in Part A 9.4 |
| Candidate rule B: `name_filler_words`, `name_branch_tag`, `street_word_swaps` | off | Part A 9.3, tested only. A branch label alone never joins, and a hotel never joins a restaurant. |
| Candidate rule C: `missing_unit_accepted` | off | Part A 9.3, tested only. It works inside P0 and P1 only; a different or unreadable unit still blocks. |
| Country | always Singapore (`country = "SG"`), whatever the batch says | Part A 7.2: WP6 is Singapore only |
| Distances in the audit record | on | Part A 11.4 |
| Distances | 1000 m search, 100 m accept, 2000 m conflict | test values from Part B, B.2 |

`MatchPolicy.as_written()` gives Part A exactly as written (X2 relaxation
off). The checks use it.

## What the plan contains

`BatchResolution.plan_dict()` returns:

- `assignments`: one per record, with the decision word:
  - `exact_provider_id` for R1;
  - `match` for R2 and R5;
  - `new_entity` for R4 and R9;
  - `ambiguous` for R3 and R6 to R8.

  `confidence` is empty (null), because no score is made. Each assignment has
  a `merge_audit_id`.
- `new_pois`: new places. An `ambiguous` record gets its own place with status
  `unresolved`.
- `audits`: one audit record per decision, with the rule, reason, evidence words,
  boxes, versions and distances in metres. It holds no names, addresses, map
  points or ratings, because audit records are kept permanently.
- `match_index`: one entry per record: the cleaned keys and cleaned copy of its
  listing's current details, with the last time they were seen (`seen_at`).
  Storage keeps these to answer the lookups, and deletes each one with its
  record.
- each new place has a `status`, and an unresolved place made by R8 names the
  place it might duplicate (`possible_duplicate_of`).

`to_plan()` and `resolve()` check this against the shared `ResolutionPlan`.
The shared models and ingestion accept it only with the proposed storage
changes (schema version 2), listed in
[student-a-proposals.md](student-a-proposals.md). Without them, every plan is
refused.

## Lookups storage needs to offer

These are listed in `CandidateLookups` (`lookups.py`). They work on listing
versions ("bundles"), not whole places, because Part A compares one source at a
time.

| Lookup | Used for |
| --- | --- |
| `source_owners`, `source_current` | R0, R1 |
| `fallback_key_sources` | R2 |
| `bundles_near`, `bundles_by_name`, `bundles_by_address`, `bundles_by_postcode`, `bundles_by_phone`, `bundles_by_website` | searches B1 to B6 |
| `place_bundles`, `place` | comparing a candidate; its status |
| `places_by_alias`, `alias_hit` | trusted other names (P1) |
| `is_verified_different` | X3 |

The searches return every match. The resolver keeps the first 100 and notes
whether more came back. A database version could pass a limit of 101 instead.

With the proposed storage changes, the database view (`ResolverView` in
`src/db/repository.py`) answers these from the `poi_match_index` table
(`src/db/match_index.py`), in the same order as the in-memory `BundleIndex`.
Every batch of both earlier test runs gives the same decisions through either.
A search first picks the listings by their keys and then reads only those
listings, so its cost depends on what it finds, not on the size of the table.

**After the end-of-project clear** (Part A 15), a Google or Yelp row is still
there, but its keys are empty and its `bundle_json` is `{}`. The matching leaves
such a listing out of every search and comparison. If the listing comes back, it
is recognised by its ID, keeps its place, and its details become the next
version. The clear must keep the rows, their IDs and their `version`.

Trusted other names and verified-different pairs have no table yet, because no
provider sends them, so those lookups return nothing.
The worked example in `synthetic-data/fixtures/staged_example/` lists every
lookup made for two small batches.

## Producer (`src/producer/`)

The producer turns saved MetaRec tool outputs into `POIObservationBatchV1`
batches:

- one mapper class per provider (`GoogleMapsMapper`, `YelpMapper`, `OsmMapper`);
- `BatchBuilder` groups the searches of one request into one batch;
- `build_batch()` builds one request's batch directly;
- every batch has its own ID, made from the time and a fingerprint of its
  content, with no search words. The report lists which searches it holds;
- an item with no name, no ID or an impossible map point is left out and
  reported. A wrong rating or review count is sent as null, and the original
  stays in `extensions`;
- `price_level` comes from the price signs only: `$` to `$$$$` are 1 to 4
  (`PriceLevel`). An amount of money, also a hotel price, stays null. The price
  text stays in `extensions.price`, and the version name of these rules in
  `extensions.price_level_rules`.

Command:

```sh
uv run python -m src.producer <folder of saved outputs> <new output folder>
```

It reads files only, and nothing else in `src/` imports it. It can be deleted
when WP7 produces the batches.

## Where later work goes

- **Joining two stored places, and undo:** the audit records leave room for a
  reviewer action. Joining needs a new write path in ingestion.
- **MetaRec sink:** call `build_batch()` and then `ingest_batch()`. Matching
  does not change.
- **Evaluation:** run several resolvers on the same batches with
  `RepeatableIds`. A new baseline is a new resolver class.
- **Rule changes after review:** change one setting or one class. The policy
  version is written into every audit record.
