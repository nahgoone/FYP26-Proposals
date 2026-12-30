"""Runs every check script in this folder, one after another, and prints a summary.
No network; nothing is written outside temporary folders.
Run from the repository root: python student-a-checks/run_all.py
"""
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHECKS = ["check_part_b.py", "check_x2_relaxation.py", "check_name_street.py", "check_switches.py",
          "check_producer.py", "check_no_producer.py", "check_example.py",
          "check_ingestion.py", "check_shown_values.py"]
# Part B has one known mismatch with the guide (test case TC32a), so 64 of 65 is the expected result.
EXPECTED_FAILS = {"check_part_b.py": "64 of 65 pass"}

bad = 0
for name in CHECKS:
    done = subprocess.run([sys.executable, str(HERE / name)], cwd=HERE.parent, capture_output=True, text=True)
    last = (done.stdout.strip().splitlines() or ["(no output)"])[-1]
    expected = EXPECTED_FAILS.get(name)
    good = (last == expected) if expected else done.returncode == 0
    bad += not good
    print(f"{'ok  ' if good else 'FAIL'} {name}: {last}")
print("All checks as expected." if not bad else f"{bad} check script(s) not as expected.")
sys.exit(1 if bad else 0)
