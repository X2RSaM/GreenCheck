from greencheck.db import get_db

#connecting to greencheck mongodb db
db = get_db()

#target sic codes
target_sic_codes = ["4911" , "4931" , "4991" , "1311" , "2911"]
company = db.edgar_companies_raw.find_one({"sic": {"$in":target_sic_codes}, "filings_10k.0": {"$exists":True}
                                           })
#company and latest 10k filing
if company:
    print ("Company details")
    print ("----")
    print ("Ticker: ", company.get("tickers"))
    print ("Industry (sic): ", company.get("sic"))
    print ("CIK: ", company.get("cik"))


    latest_filing = company["filings_10k"][0]

    print ("Latest 10k filing")
    print ("----")
    print ("Filing date: ", latest_filing.get("filing_date"))
    print ("Report date: ", latest_filing.get("report_date"))
    print ("Accession number: ", latest_filing.get("accession_number"))
    print ("Document: ", latest_filing.get("primary_document"))

else:
    print("no matching with 10k filing")