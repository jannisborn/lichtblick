import pytest

import library


@pytest.fixture(autouse=True)
def scanner_budget(monkeypatch):
    # The test runner also holds a TLS server, Pillow fixtures and pytest.
    # tests/bench.py measures the unmodified service in its own process.
    monkeypatch.setattr(library, "SCAN_RSS_LIMIT", 500_000_000)
