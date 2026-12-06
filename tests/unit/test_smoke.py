"""Smoke test so CI has something real to run until M1 lands."""

import sys


def test_python_version_is_312() -> None:
    assert sys.version_info[:2] == (3, 12)
