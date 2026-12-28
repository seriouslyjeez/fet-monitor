#!/usr/bin/env python3
"""Run the tests, one process for each test file, several files at once: python3 tools/run_tests.py [-j N] [name ...]

name: a part of a file's name (only those files run). Each file runs as `python3 -m unittest tests.<file>`, so a
failure is run again on its own the same way. The exit status is 1 if any file fails."""
import argparse
import concurrent.futures
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIRST = ("test_layout", "test_install", "test_firmware_host", "test_update_helper", "test_deeptens_link")   # the longest


def run(name: str) -> tuple:
    start = time.monotonic()
    r = subprocess.run([sys.executable, "-m", "unittest", "tests." + name], cwd=ROOT, stdin=subprocess.DEVNULL,
                       capture_output=True, text=True, errors="replace")
    ran = re.findall(r"^Ran (\d+) tests? in ", r.stderr, re.M)
    skipped = re.findall(r"^(?:OK|FAILED) \(.*?skipped=(\d+)", r.stderr, re.M)
    return name, r, int(ran[-1]) if ran else 0, int(skipped[-1]) if skipped else 0, time.monotonic() - start


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("-j", type=int, default=min(8, os.cpu_count() or 1), help="files at once (default %(default)s)")
    ap.add_argument("name", nargs="*")
    a = ap.parse_args()
    names = sorted(p.stem for p in (ROOT / "tests").glob("test_*.py"))
    if a.name:
        names = [n for n in names if any(part in n for part in a.name)]
    if not names:
        print("no test file has that name")
        return 1
    names.sort(key=lambda n: FIRST.index(n) if n in FIRST else len(FIRST))
    start, tests, skips, failed = time.monotonic(), 0, 0, []
    with concurrent.futures.ThreadPoolExecutor(max(1, a.j)) as pool:
        for done in concurrent.futures.as_completed([pool.submit(run, n) for n in names]):
            name, r, ran, skipped, seconds = done.result()
            tests, skips = tests + ran, skips + skipped
            if r.returncode != 0:
                failed.append(name)
                print("\n===== %s failed =====\n%s%s" % (name, r.stdout[-4000:], r.stderr[-12000:]), flush=True)
            else:
                print("ok  %-28s %4d tests %6.1f s" % (name, ran, seconds), flush=True)
    print("\nRan %d tests from %d files in %.0f s, %d skipped" % (tests, len(names), time.monotonic() - start, skips))
    print("FAILED: " + " ".join(sorted(failed)) if failed else "OK")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
