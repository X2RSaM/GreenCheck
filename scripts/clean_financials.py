from ingest_companies import get_collection
from datetime import date

REVENUE_ORDER = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "RegulatedAndUnregulatedOperatingRevenue",
    "ElectricUtilityRevenue",
]
# first_name = list(doc["revenue_facts"].keys())[0]
# print(doc["revenue_facts"][first_name][0]).  For testing purpose i used it 
def best_per_year(entries):
    best = {}
    for entry in entries:
        if entry["form"] == "10-K" and entry["fp"] == "FY":
            if "start" not in entry:
                continue
            days = (date.fromisoformat(entry["end"]) - date.fromisoformat(entry["start"])).days
            if 350 <= days <= 380:
                year = int(entry["end"][:4])
                if year not in best or entry["filed"] > best[year]["filed"]:
                    best[year] = entry
    return best

def annual_revenue(revenue_facts):
    final = {}
    for name in REVENUE_ORDER:
        entries = revenue_facts.get(name, [])
        per_year = best_per_year(entries)
        for year in per_year:
            if year not in final:
                per_year[year]["concept"] = name
                final[year] = per_year[year]
    return final


def main():
    facts_col = get_collection("edgar_facts_raw")

    fin_col = get_collection("financials")
    fin_col.create_index([("cik", 1), ("year", 1)], unique=True)
    for doc in facts_col.find({}):
        best = annual_revenue(doc.get("revenue_facts", {}))
        for year in best:
            entry = best[year]
            record = {
                "cik": doc["cik"],
                "year": year,
                "revenue_usd": entry["val"],
                "filed": entry["filed"],
                "concept": entry["concept"],
                "period_start": entry["start"],
                "period_end": entry["end"],
            }
            fin_col.update_one({"cik": record["cik"], "year": year}, {"$set": record}, upsert=True)
    print("Financial records:", fin_col.count_documents({}))

if __name__ == "__main__":
    main()