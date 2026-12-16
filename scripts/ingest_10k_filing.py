import argparse
from bs4 import BeautifulSoup
import io
from datetime import datetime, timezone
from gridfs import GridFSBucket

from greencheck.db import get_db
from greencheck.filing_retrieval import download_filing

REPORTING_YEARS = ["2019", "2020", "2021" , "2022", "2023"]
TARGET_SIC_CODES = ["4911", "4931", "4991", "1311", "2911"]
MAX_TEXT_BYTES = 14 * 1024 * 1024  # 14 MB

def build_filing_url(cik, accession_number, primary_document):

    cik_number = str(int(cik))
    accession_number_url = accession_number.replace("-" , "")
    url = ("https://www.sec.gov/Archives/edgar/data/" + cik_number + "/" + accession_number_url + "/" + primary_document)
    return url

def clean_html_to_text(html_content):

    soup = BeautifulSoup(html_content, "html.parser")

    for element in soup.find_all(["table", "script", "style"]):
        element.decompose()

    for element in list(soup.find_all(True)):

        if element.parent is None:
            continue

        if element.has_attr("hidden"):
            element.decompose()
            continue

        style = element.get("style", "")

        if "distance:none" in style or "visibility:hidden" in style:

                element.decompose()

    body = soup.find("body")

    if body is None:
        body = soup

    block_tags = ["p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6"]
    paragraphs = []

    for element in body.find_all(block_tags):

        if element.find(block_tags) is not None:
            continue

        paragraph = element.get_text(strip=True)
        
        if paragraph:
            paragraphs.append(paragraph)

    full_text = body.get_text(
        separator="\n",
        strip=True
    )

    return full_text
#--------------
def main():

    parser = argparse.ArgumentParser(
        description="Download and store company 10-K filings."
    )

    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Maximum number of companies to process."
    )

    args = parser.parse_args()

    if args.limit is not None and args.limit <= 0:
        parser.error("--limit must be a positive number.")
    db = get_db()

    companies_collection = db["edgar_companies_raw"]
    filing_collection = db["filings_raw"]

    filing_collection.create_index(
        "accession_number",
        unique=True
    )

    filing_bucket = GridFSBucket(
        db,
        bucket_name=" filing_html"
    )

    company_query = {
        "sic": {"$in": TARGET_SIC_CODES}
    }

    total_companies = companies_collection.count_documents(
        company_query
    )

    company_cursor = companies_collection.find(company_query)

    if args.limit is not None:
        company_cursor = company_cursor.limit(args.limit)

    print("COMPANIES AVAILABLE:", total_companies)

    if args.limit is not None:
        print("COMPANIES TO PROCESS:", min(args.limit, total_companies))

    stored_count = 0
    skipped_count = 0
    not_found_count = 0
    failed_count = 0

    for company in company_cursor:
        cik = company.get("cik")
        company_name = company.get("name")
        print("\nPROCESSING COMPANY:", company_name, cik)
        for filing in company.get("filings_10k", []):
            report_date = filing.get("report_date")
            if not report_date:
                continue
            reporting_year = report_date[:4]
            if reporting_year not in REPORTING_YEARS:
                continue
            accession_number = filing.get("accession_number")
            primary_document = filing.get("primary_document")
            if not accession_number or not primary_document:
                skipped_count += 1
                continue
            existing_filing = filing_collection.find_one(
                {"accession_number": accession_number}
            )
            if existing_filing is not None and existing_filing.get("text"):
                print("STORED ALREADY:", company_name, reporting_year)
                skipped_count += 1
                continue
            try:
                filing_url = build_filing_url(
                    cik,
                    accession_number,
                    primary_document
                )
                print("DOWNLOADING:", company_name, reporting_year)
                html_content = download_filing(filing_url)
                if html_content is None:
                    print("404 NOT FOUND:", company_name, reporting_year)
                    not_found_count += 1
                    continue
                extracted_text = clean_html_to_text(html_content)
                if not extracted_text:
                    print("NO TEXT EXTRACTED:", company_name, reporting_year)
                    failed_count += 1
                    continue
                text_bytes = extracted_text.encode("utf-8")
                text_truncated = False
                if len(text_bytes) > MAX_TEXT_BYTES:
                    extracted_text = text_bytes[:MAX_TEXT_BYTES].decode(
                        "utf-8",
                        errors="ignore"
                    )
                    text_truncated = True 
                html_file_id = filing_bucket.upload_from_stream(
                    primary_document,
                    io.BytesIO(html_content.encode("utf-8")),
                    metadata={
                        "cik": cik,
                        "accession_number": accession_number,
                        "reporting_year": reporting_year
                    }
                )
                filing_document = {
                    "cik": cik,
                    "company_name": company_name,
                    "accession_number": accession_number,
                    "year": int(reporting_year),
                    "filing_date": filing.get("filing_date"),
                    "source_url": filing_url,
                    "text": extracted_text,
                    "n_chars": len(extracted_text),
                    "text_truncated": text_truncated,
                    "html_file_id": html_file_id,
                    "fetched_at": datetime.now(timezone.utc)
                }
                filing_collection.replace_one(
                    {"accession_number": accession_number},
                    filing_document,
                    upsert=True
                )
                stored_count += 1
                print("STORED SUCCESSFULLY:", company_name, reporting_year)
            except Exception as error:
                failed_count += 1
                print(
                    "FAILED:",
                    company_name,
                    reporting_year,
                    error
                )
    print("\n----RETRIEVAL SUMMARY ----")
    print("Companies available:", total_companies)
    print("Filings stored:", stored_count)
    print("Filings skipped:", skipped_count)
    print("404 not found:", not_found_count)
    print("Failed:", failed_count)
    print("----")
    
if __name__ == "__main__":
    main()

