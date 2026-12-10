"""Download revenue figures from SEC EDGAR "company facts" into MongoDB (edgar_facts_raw).

Only for companies in the chosen industries (SIC codes), read from edgar_companies_raw,
so run ingest_edgar_companies.py first.

Usage:
  python scripts/ingest_edgar_facts.py --limit 5            # test run
  python scripts/ingest_edgar_facts.py                      # all target companies
  python scripts/ingest_edgar_facts.py --sic 4911 4931      # other industries
"""
import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from greencheck.db import get_db  # noqa: E402
from greencheck.edgar_client import COMPANYFACTS_URL, EdgarError, fetch_json  # noqa: E402

COMPANIES = "edgar_companies_raw"
COLLECTION = "edgar_facts_raw"

# Agree these with the team. Electric utilities + oil & gas by default.
DEFAULT_SIC = ["4911", "4931", "4991", "1311", "2911"]

# Companies report revenue under different XBRL names - keep all of them for now,
# the cleaning step decides which one to use per company and year.
REVENUE_CONCEPTS = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "RevenueFromContractWithCustomerIncludingAssessedTax",
    "SalesRevenueNet",
    "RegulatedAndUnregulatedOperatingRevenue",
    "ElectricUtilityRevenue",
]


def extract_revenue_facts(companyfacts):
    """Return {concept: [fact, ...]} for the revenue concepts this company reports (USD only).

    We store only these, not the whole file: some company-facts files are very large
    and MongoDB documents are limited to 16 MB.
    """
    usgaap = companyfacts.get("facts", {}).get("us-gaap", {})
    found = {}
    for concept in REVENUE_CONCEPTS:
        facts = usgaap.get(concept, {}).get("units", {}).get("USD", [])
        if facts:
            found[concept] = facts
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--sic", nargs="+", default=DEFAULT_SIC, help="SIC industry codes to include")
    parser.add_argument("--limit", type=int, default=None, help="only process the first N companies")
    args = parser.parse_args()

    db = get_db()
    col = db[COLLECTION]
    col.create_index("cik", unique=True)

    # Query our own raw collection for the target companies
    query = {"sic": {"$in": args.sic}}
    targets = [doc["cik"] for doc in db[COMPANIES].find(query, {"cik": 1, "_id": 0})]
    if not targets:
        print(f"No companies with SIC {args.sic} in {COMPANIES}. Run ingest_edgar_companies.py first.")
        sys.exit(1)
    if args.limit:
        targets = targets[: args.limit]

    already = set(col.distinct("cik"))
    todo = [c for c in targets if c not in already]
    print(f"{len(targets)} target companies, {len(already)} already stored, {len(todo)} to fetch.")

    stored = no_xbrl = no_revenue = failed = fact_count = 0
    for cik10 in todo:
        url = COMPANYFACTS_URL.format(cik10=cik10)
        try:
            companyfacts = fetch_json(url)
        except EdgarError as exc:
            failed += 1
            print(f"  x {cik10}: {exc}")
            continue
        if companyfacts is None:
            no_xbrl += 1
            continue
        revenue = extract_revenue_facts(companyfacts)
        if not revenue:
            no_revenue += 1
        n_facts = sum(len(v) for v in revenue.values())
        col.update_one(
            {"cik": cik10},
            {"$set": {
                "cik": cik10,
                "entity_name": companyfacts.get("entityName"),
                "revenue_facts": revenue,
                "n_revenue_facts": n_facts,
                "source_url": url,
                "fetched_at": datetime.now(timezone.utc),
            }},
            upsert=True,
        )
        stored += 1
        fact_count += n_facts

    print("\nDone.")
    print(f"  companies stored now:        {stored}")
    print(f"  revenue facts stored now:    {fact_count}")
    print(f"  no XBRL data (404):          {no_xbrl}")
    print(f"  stored but no revenue found: {no_revenue}")
    print(f"  failed:                      {failed}")
    total = list(col.aggregate([{"$group": {"_id": None, "n": {"$sum": "$n_revenue_facts"}}}]))
    print(f"  total companies in {COLLECTION}: {col.count_documents({})}")
    print(f"  total revenue facts in {COLLECTION}: {total[0]['n'] if total else 0}")


if __name__ == "__main__":
    main()