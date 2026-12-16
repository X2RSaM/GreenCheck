from ingest_companies import fetch_json, get_collection
from datetime import datetime, timezone

REVENUE_NAMES = [
    "Revenues",
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "SalesRevenueNet",
    "RegulatedAndUnregulatedOperatingRevenue",
    "ElectricUtilityRevenue",
]  # Other revenue name, because most i found that they use these name for revenue. 

companies_col = get_collection("edgar_companies_raw")
facts_col = get_collection("edgar_facts_raw")

# Creating a function getting the revenue and usgaap data 
def extract_revenue_facts(facts):
    usgaap = facts.get("facts", {}).get("us-gaap", {})
    revenue_facts = {}
    for name in REVENUE_NAMES:
        entries = usgaap.get(name, {}).get("units", {}).get("USD", [])
        if entries:
            revenue_facts[name] = entries
    
    return revenue_facts

def main():
    facts_col.create_index("cik", unique=True)
    companies = companies_col.find({})
    already_saved = set(facts_col.distinct("cik"))
    stored = 0
    skipped = 0

    for i, company in enumerate(companies, start=1):
        
        cik10 = company["cik"]
        if cik10 in already_saved:  # check if any company already exist if yes then skip it 
            continue
        
        url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json" # getting the company's financial data from the SEC API
        facts = fetch_json(url)
        if facts is None:
            skipped += 1
            continue
        print(facts.get("entityName"))
        revenue_facts = extract_revenue_facts(facts)
        print("Found:", list(revenue_facts.keys()))
        doc = {
            "cik": cik10,
            "entity_name": facts.get("entityName"),
            "revenue_facts": revenue_facts,
            "fetched_at": datetime.now(timezone.utc),
        }
        facts_col.update_one({"cik": cik10}, {"$set": doc}, upsert=True)
        stored += 1
        if i % 200 == 0:
            print(f"{i} done")

    print(f"Stored: {stored}, Skipped: {skipped}")
    print(f"Total in edgar_facts_raw: {facts_col.count_documents({})}")

if __name__ == "__main__":
    main()