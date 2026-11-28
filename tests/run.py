# SPDX-License-Identifier: GPL-3.0-only
"""Zero-dependency test harness.

The test functions are plain pytest-shaped callables, so the suite also runs
under ``pytest`` unchanged; this runner exists so it can be executed with a
bare python3 (the Steam Deck has no pytest, and the suite has no deps).
"""

from __future__ import annotations

import asyncio
import importlib
import inspect
import os
import sys
import time
import traceback

TESTS_DIR = os.path.dirname(os.path.realpath(__file__))
REPO_ROOT = os.path.dirname(TESTS_DIR)
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)


def run(module_names: list[str] | None = None) -> int:
    failures: list[str] = []
    passed = 0
    started = time.monotonic()

    names = module_names or sorted(
        f for f in os.listdir(TESTS_DIR)
        if f.startswith("test_") and f.endswith(".py")
    )

    for name in names:
        module = importlib.import_module(name[:-3])
        tests = sorted(
            (n, fn) for n, fn in vars(module).items()
            if n.startswith("test_") and callable(fn)
        )
        for test_name, fn in tests:
            label = f"{name[:-3]}::{test_name}"
            try:
                if inspect.iscoroutinefunction(fn):
                    asyncio.run(fn())
                else:
                    fn()
            except BaseException:
                failures.append(label)
                print(f"FAIL  {label}")
                traceback.print_exc()
                print()
            else:
                passed += 1
                print(f"ok    {label}")

    elapsed = time.monotonic() - started
    print()
    print(f"{passed} passed, {len(failures)} failed in {elapsed:.2f}s")
    if failures:
        print()
        for label in failures:
            print(f"  FAILED: {label}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:] or None))
