"""Checks that the producer can be taken out without breaking anything.

Copies codebase/ into a temporary folder (deleted at the end) without
src/producer, then, in a separate Python process using that copy only:
imports every module under src/, and runs one invented batch through the
staged resolver.
No network. Run from the repository root: python student-a-checks/check_no_producer.py
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CODEBASE = Path(__file__).resolve().parent.parent / "codebase"

PROBE = r'''
import importlib, pkgutil, sys
sys.path.insert(0, ".")
import src
names = [m.name for m in pkgutil.walk_packages(src.__path__, "src.") if not m.name.endswith("__main__")]
assert not any(n.startswith("src.producer") for n in names), "producer still present"
for n in names:
    importlib.import_module(n)
from src.resolution.staged import StagedResolver, RepeatableIds
from src.resolution.staged.lookups import BundleIndex
batch = {"schema_version": "poi-observation-batch/1.0", "batch_id": "b1", "request_id": "r1",
         "captured_at": "2026-12-18T00:00:00Z", "query_context": {"domain": "restaurant"},
         "extensions": {"country": "SG"},
         "observations": [{"observation_id": "o1", "rank": 1, "provider_id": "serpapi-google-maps",
                           "provider_record_id": "g-1", "tool_name": "example.search",
                           "observed_at": "2026-12-18T00:00:00Z", "name": "Example Cafe",
                           "address": "1 Example Road, Singapore 100001",
                           "coordinates": {"latitude": 1.3, "longitude": 103.8},
                           "raw_payload_hash": "sha256:1", "retention_class": "project-use"}]}
plan = StagedResolver(ids=RepeatableIds()).resolve_detailed(batch, BundleIndex()).plan_dict()
print(len(names), "modules imported;", plan["assignments"][0]["decision"])
'''

with tempfile.TemporaryDirectory() as tmp:
    copy = Path(tmp) / "codebase"
    shutil.copytree(CODEBASE, copy, ignore=shutil.ignore_patterns("producer", "__pycache__", "*.egg-info", ".venv"))
    done = subprocess.run([sys.executable, "-I", "-c", PROBE], cwd=copy, capture_output=True, text=True)

ok = done.returncode == 0 and done.stdout.strip().endswith("new_entity")
print(done.stdout.strip() or done.stderr.strip().splitlines()[-1])
print(f"Without the producer: {'1 passed, 0 failed' if ok else '0 passed, 1 failed'}")
sys.exit(0 if ok else 1)
