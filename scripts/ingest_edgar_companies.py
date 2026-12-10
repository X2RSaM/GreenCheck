"""Download company details from SEC EDGAR into MongoDB (edgar_companies_raw).

One record = one SEC-registered company: name, industry (SIC) and its list of 10-K filings.

Usage (from the project root):
  python scripts/ingest_edgar_companies.py --limit 20     # test run
  python scripts/ingest_edgar_companies.py                # all ~10,000 companies (~25 min)

Safe to re-run: companies already stored are skipped, so a crash can just be restarted.
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from greencheck.db import get_db  # noqa: E402
from greencheck.edgar_client import (  # noqa: E402
    SUBMISSIONS_URL, EdgarError, fetch_json, get_company_list,
)

COLLECTION = "edgar_companies_raw"


def extract_10k_filings(submission):
    """Pick the 10-K rows out of the parallel lists in filings.recent."""
    recent = submission.get("filings", {}).get("recent", {})
    rows = zip(
        recent.get("form", []),
        recent.get("accessionNumber", []),
        recent.get("filingDate", []),
        recent.get("reportDate", []),
        recent.get("primaryDocument", []),
    )
    return [
        {
            "accession_number": acc,
            "filing_date": filed,
            "report_date": period,
            "primary_document": doc,
        }
        for form, acc, filed, period, doc in rows
        if form == "10-K"
    ]


def build_document(cik10, submission, url):
    """Keep only the fields GreenCheck needs from the (large) submissions JSON."""
    return {
        "cik": cik10,
        "name": submission.get("name"),
        "sic": submission.get("sic"),
        "sic_description": submission.get("sicDescription"),
        "tickers": submission.get("tickers", []),
        "exchanges": submission.get("exchanges", []),
        "state_of_incorporation": submission.get("stateOfIncorporation"),
        "filings_10k": extract_10k_filings(submission),
        "source_url": url,
        "fetched_at": datetime.now(timezone.utc),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--limit", type=int, default=None, help="only process the first N companies")
    args = parser.parse_args()

    db = get_db()
    col = db[COLLECTION]
    col.create_index("cik", unique=True)

    ciks = get_company_list()
    if args.limit:
        ciks = ciks[: args.limit]
    already = set(col.distinct("cik"))
    todo = [c for c in ciks if c not in already]
    print(f"{len(ciks)} companies in list, {len(already)} already stored, {len(todo)} to fetch.")

    stored = not_found = failed = 0
    for i, cik10 in enumerate(todo, start=1):
        url = SUBMISSIONS_URL.format(cik10=cik10)
        try:
            submission = fetch_json(url)
        except EdgarError as exc:
            failed += 1
            print(f"  x {cik10}: {exc}")
            continue
        if submission is None:
            not_found += 1
            continue
        col.update_one({"cik": cik10}, {"$set": build_document(cik10, submission, url)}, upsert=True)
        stored += 1
        if i % 100 == 0:
            print(f"  {i}/{len(todo)} processed")

    print("\nDone.")
    print(f"  stored now:     {stored}")
    print(f"  not found (404): {not_found}")
    print(f"  failed:          {failed}")
    print(f"  total in {COLLECTION}: {col.count_documents({})}")


if __name__ == "__main__":
    main()