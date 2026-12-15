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


    print("Available 10-K filing")
    print("----")
    for filing in company ["filings_10k"]:

        print ("Filing date: ", filing.get("filing_date"))
        print ("Report date: ", filing.get("report_date"))
        print ("Accession number: ", filing.get("accession_number"))
        print ("Document: ", filing.get("primary_document"))
        print("---")