from clean_financials import best_per_year
import pytest
from ingest_companies import get_collection


def test_keeps_latest_filed():
    entries = [
        {"form": "10-K", "fp": "FY", "start": "2023-01-01", "end": "2023-12-31",
         "val": 100, "filed": "2024-02-01"},
        {"form": "10-K", "fp": "FY", "start": "2023-01-01", "end": "2023-12-31",
         "val": 120, "filed": "2025-02-01"},
    ]

    result = best_per_year(entries)
    assert result[2023]["val"] == 120

def test_skips_entry_without_start():
    entries = [
        {"form": "10-K", "fp": "FY", "start": "2022-01-01", "end": "2022-12-31",
         "val": 50, "filed": "2023-02-01"},
        {"form": "10-K", "fp": "FY", "end": "2023-12-31",
         "val": 999, "filed": "2024-02-01"},
    ]
    result = best_per_year(entries)
    assert 2022 in result
    assert 2023 not in result

def test_clear_error_when_mongodb_unreachable(monkeypatch):
    monkeypatch.setenv("MONGO_URI", "mongodb://localhost:1")
    with pytest.raises(SystemExit):
        get_collection()