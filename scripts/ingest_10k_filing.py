import argparse
from bs4 import BeautifulSoup
import io
from datetime import datetime, timezone
from gridfs import GridFSBucket

from greencheck.db import get_db
from greencheck.filing_retrieval import download_filing

#specifying years included in the project
REPORTING_YEARS = ["2019", "2020", "2021" , "2022", "2023"]
TARGET_SIC_CODES = ["4911", "4931", "4991", "1311", "2911"]
MAX_TEXT_BYTES = 14 * 1024 * 1024  # 14 MB

def build_filing_url(cik, accession_number, primary_document):

    #to remove leading any zeros from CIK
    cik_number = str(int(cik))

    #remove hyphesn
    accession_number_url = accession_number.replace("-" , "")

    #building the sec url
    url = ("https://www.sec.gov/Archives/edgar/data/" + cik_number + "/" + accession_number_url + "/" + primary_document)
    return url


#converting html to text, removes tables, scripts, styles, hidden xbrl content, preserves para breaks
def clean_html_to_text(html_content):
    """
    Convert downloaded 10-K HTML into readable plain text.
    Remove tables, scripts, styles and hidden content.
    Preserve paragraph breaks.
    """

    soup = BeautifulSoup(html_content, "html.parser")

    # Remove unwanted elements
    for element in soup.find_all(["table", "script", "style"]):
        element.decompose()

    # Remove hidden elements
    for element in list(soup.find_all(True)):

        if element.parent is None:
            continue

        if element.has_attr("hidden"):
            element.decompose()
            continue

        style = element.get("style", "")

        if "distance:none" in style or "visibility:hidden" in style:
            #style = style.lower().replace(" ", "")

            #if "display:none" in style or "visibility:hidden" in style:
                element.decompose()

    # Find the document body
    body = soup.find("body")

    if body is None:
        body = soup


    #identifying html elements that represent seoearate blocks
    block_tags = ["p", "div", "br", "h1", "h2", "h3", "h4", "h5", "h6"]
    paragraphs = []

    #finding block of text that do not have any other block elements
    for element in body.find_all(block_tags):

        if element.find(block_tags) is not None:
            continue

        paragraph = element.get_text(strip=True)
        
        if paragraph:
            paragraphs.append(paragraph)
        
    # Extract text from the entire body, not only <p> tags
    full_text = body.get_text(
        separator="\n",
        strip=True
    )

    return full_text
#--------------



def main():

    # Read the optional company limit from the command line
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

    # Connect to MongoDB
    db = get_db()

    companies_collection = db["edgar_companies_raw"]
    filing_collection = db["filings_raw"]

    # Prevent duplicate filing records
    filing_collection.create_index(
        "accession_number",
        unique=True
    )

    # Keep the existing GridFS bucket name
    filing_bucket = GridFSBucket(
        db,
        bucket_name=" filing_html"
    )

    # Select companies from the five required SIC groups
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

    # Keep track of processing results
    stored_count = 0
    skipped_count = 0
    not_found_count = 0
    failed_count = 0

    # Process each selected company
    for company in company_cursor:

        cik = company.get("cik")
        company_name = company.get("name")

        print("\nPROCESSING COMPANY:", company_name, cik)

        # Check the company's available 10-K filings
        for filing in company.get("filings_10k", []):

            report_date = filing.get("report_date")

            if not report_date:
                continue

            reporting_year = report_date[:4]

            # Only process reporting years 2019 to 2023
            if reporting_year not in REPORTING_YEARS:
                continue

            accession_number = filing.get("accession_number")
            primary_document = filing.get("primary_document")

            if not accession_number or not primary_document:
                skipped_count += 1
                continue

            # Skip filings that already have extracted text
            existing_filing = filing_collection.find_one(
                {"accession_number": accession_number}
            )

            if existing_filing is not None and existing_filing.get("text"):
                print("STORED ALREADY:", company_name, reporting_year)
                skipped_count += 1
                continue

            try:

                # Build the SEC filing URL
                filing_url = build_filing_url(
                    cik,
                    accession_number,
                    primary_document
                )

                print("DOWNLOADING:", company_name, reporting_year)

                # Download the original HTML
                html_content = download_filing(filing_url)

                if html_content is None:
                    print("404 NOT FOUND:", company_name, reporting_year)
                    not_found_count += 1
                    continue

                # Convert HTML into readable text
                extracted_text = clean_html_to_text(html_content)

                if not extracted_text:
                    print("NO TEXT EXTRACTED:", company_name, reporting_year)
                    failed_count += 1
                    continue

                # Check the size of the extracted text
                text_bytes = extracted_text.encode("utf-8")
                text_truncated = False

                if len(text_bytes) > MAX_TEXT_BYTES:

                    extracted_text = text_bytes[:MAX_TEXT_BYTES].decode(
                        "utf-8",
                        errors="ignore"
                    )

                    text_truncated = True

                # Store the original HTML in GridFS
                html_file_id = filing_bucket.upload_from_stream(
                    primary_document,
                    io.BytesIO(html_content.encode("utf-8")),
                    metadata={
                        "cik": cik,
                        "accession_number": accession_number,
                        "reporting_year": reporting_year
                    }
                )

                # Prepare the filing document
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

                # Insert or update the filing record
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

    # Display final processing summary
    print("\n----RETRIEVAL SUMMARY ----")
    print("Companies available:", total_companies)
    print("Filings stored:", stored_count)
    print("Filings skipped:", skipped_count)
    print("404 not found:", not_found_count)
    print("Failed:", failed_count)
    print("----")


if __name__ == "__main__":
    main()

