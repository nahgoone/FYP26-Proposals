# Student A checks

These scripts check the staged resolver (`codebase/src/resolution/staged/`)
and the producer (`codebase/src/producer/`).

They sit outside `codebase/`, so they are not part of the delivered package.
`codebase/AGENTS.md` asks for separate scripts, not pytest files, so they are
plain Python scripts. They:

- use invented records only;
- make no network calls;
- write nothing except to temporary folders, which are deleted afterwards. The
  one exception is `check_example.py --write`.

Run them from the repository root, with the project environment:

```sh
cd codebase && uv sync --python 3.12 && cd ..
codebase/.venv/bin/python student-a-checks/run_all.py
```

| Script | What it checks | Expected |
| --- | --- | --- |
| `check_part_b.py` | The test cases TC1 to TC34, PD, SY, CT, B.9 and RB01 of Match Guide Part B, run end to end | 63 of 63 |
| `check_address_reader.py` | The address reader and the Singapore setting: every row of the guide's address table (Part A 7.2), other ways of writing units and house numbers, and TC35, TC36 and BT01 | 79 passed |
| `check_x2_relaxation.py` | The X2 relaxation (a different name at the same address), off and on | 7 passed |
| `check_name_street.py` | The three switches of candidate rule B: off by default; when on, only the intended cases change | 170 passed |
| `check_candidate_rules.py` | The candidate rules A, B and C, all off by default (BT32 to BT38) | 30 passed |
| `check_switches.py` | Default settings; R2 on and off; P2 on and off; which same-batch records are visible; the plan format and its distances; the same-provider flag; the cut-off address search; removing one rule class | 44 passed |
| `check_fallback_key.py` | The fallback key and rule R2 for a record with no listing ID (BT24 to BT31): the five parts, when it may join, and the key saved in the database | 27 passed |
| `check_producer.py` | Producer rules on invented saved outputs: the mapping, the batch IDs, the price signs, what is dropped and what is kept (BT03, BT15, BT16, BT17, BT20) | 84 passed |
| `check_no_producer.py` | Without `src/producer/`, every other module still imports, and a batch is still decided | 1 passed |
| `check_example.py` | The worked example in `codebase/synthetic-data/fixtures/staged_example/` is rebuilt exactly | 3 passed |
| `check_ingestion.py` | The proposed storage changes, on temporary databases: the example through ingestion, an unsure listing coming back, the plan rules, the same listing in another domain, the existing resolver, upgrading version 0 and 1 databases, and expiry cleanup | 39 passed |
| `check_match_index.py` | The match index: the newest record counts (BT13), the matching after the end-of-project clear, the same answers as the in-memory index on 480 random records, and no search reads the whole table | 21 passed |
| `check_local_search.py` | Unresolved places in the app search, with their `status` (BT10, BT19), also through the MCP server's output check | 10 passed |
| `check_shown_values.py` | Which source's value is shown for each field (Match Guide Part A 11.6): the order of sources, the rating pair, two listings of one provider, and old values | 30 passed |
| `run_all.py` | Runs all of the above | "All checks as expected." |

`harness.py` is shared by the scripts. It provides `MemoryStore`, an
in-memory stand-in for storage that offers the lookups the resolver needs, and
a batch runner.

You can also run a folder of batches through the resolver and write the
decisions to a new folder:

```sh
codebase/.venv/bin/python student-a-checks/harness.py BATCH_FOLDER OUT_FOLDER --order ORDER.json
```
