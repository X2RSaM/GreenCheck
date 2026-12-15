import os
import time
import requests
from datetime import datetime, timezone
from pymongo import MongoClient
from pymongo.errors import ServerSelectionTimeoutError
from dotenv import load_dotenv
load_dotenv()
HEADERS = {"User-Agent": os.getenv("SEC_USER_AGENT")}

def get_collection(name="edgar_companies_raw"):
    client = MongoClient(os.getenv("MONGO_URI", "mongodb://localhost:27017"), serverSelectionTimeoutMS=3000)
    try:
        client.admin.command("ping")
    except ServerSelectionTimeoutError:
        raise SystemExit("MongoDB is not running. Start it with: docker compose up -d")
    db = client["greencheck"]
    col = db[name] 
    return col




# Function to fetch the list of companies from the SEC API
def get_company_list():
    list_of_companies_url = "https://www.sec.gov/files/company_tickers.json"
    list_response = requests.get(list_of_companies_url, headers=HEADERS, timeout=30)
    companies_data = list_response.json()
    print(companies_data["0"])  # Print the first company in the list
    print(f"Number of companies: {len(companies_data)}")
    ciks = set()

    for company in companies_data.values():
        cik = str(company["cik_str"]).zfill(10)
        ciks.add(cik)
    ciks = sorted(ciks)
    return ciks 



def fetch_json(url):
    """GET a URL and return the JSON as a dict."""    
    try:
        response = requests.get(url, headers=HEADERS, timeout=30)
        time.sleep(0.12)
    
        if response.status_code == 404:
            print(f" {url} : Not found, skipping.")
            return None
        if response.status_code != 200:
            print(f"Error fetching data for CIK {url}: {response.status_code}")
            return None
        return response.json()
    
    except requests.exceptions.RequestException as e:
        print(f"Error fetching data for CIK {url}: {e}")
        
        return None

# To extract 10-K fillings from the recent filings data
def extract_10k_filings(recent):
    filings_10k = []
    for form, acc, date, period, doc_name in zip(recent["form"], recent["accessionNumber"],recent["filingDate"], recent["reportDate"],recent["primaryDocument"]):        
        if form == "10-K":
            filings_10k.append({"accession_number": acc, "filing_date": date ,"report_date": period, "primary_document": doc_name})
    return filings_10k

def build_document(ciks10, data, filings_10k):
    doc = {"cik": ciks10, "name": data["name"], "sic": data.get("sic"), "filings_10k": filings_10k, "fetched_at": datetime.now(timezone.utc)}
    return doc

def main():
    col = get_collection()
    col.create_index("cik", unique=True)
    ciks = get_company_list()
    print("Unique Companies:", len(ciks))

    already_saved = set(col.distinct("cik"))

    # getting exact number of companies in the collection for the report 
    stored = 0 
    skipped = 0

    for i, ciks10 in enumerate(ciks, start=1): # Limit to first 20 for testing
        if ciks10 in already_saved:
            continue 
        
        url = f"https://data.sec.gov/submissions/CIK{ciks10}.json"
        data = fetch_json(url)
        if data is None:
            skipped += 1
            continue
        recent = data["filings"]["recent"]
        filings_10k = extract_10k_filings(recent)

        

        doc = build_document(ciks10, data, filings_10k)
        col.update_one({"cik": doc["cik"]}, {"$set": doc}, upsert=True)
        stored += 1
        if i % 100 == 0:
            print(f"{i} done")

    print(f"Stored: {stored}, Skipped: {skipped}")
    print(f"Total companies in collection: {col.count_documents({})}")

if __name__ == "__main__":
    main()
