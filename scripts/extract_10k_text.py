

import re
from datetime import datetime, timezone

from greencheck.db import get_db


def split_into_paragraphs(filing_text):
    
    #Split the cleaned 10-K filing text into paragraphs.

    #Remove empty paragraphs and unnecessary extra spaces.
    

    paragraphs = filing_text.splitlines()

    cleaned_paragraphs = []

    for paragraph in paragraphs:

        paragraph = re.sub(r"\s+", " ", paragraph).strip()

        if paragraph:
            cleaned_paragraphs.append(paragraph)

    return cleaned_paragraphs


def main():

    # Connect to MongoDB
    db = get_db()

    # Select the collections
    filings_collection = db["filings_raw"]
    paragraphs_collection = db["filing_paragraphs"]

    # Create an index to prevent duplicate paragraphs
    paragraphs_collection.create_index(
        [("accession_number", 1), ("paragraph_number", 1)],
        unique=True
    )

    # Read all stored 10-K filings
    filings = filings_collection.find(
        {},
        {
            "cik": 1,
            "company_name": 1,
            "accession_number": 1,
            "year": 1,
            "source_url": 1,
            "text": 1
        }
    )

    # Keep track of the results
    processed_count = 0
    skipped_count = 0
    failed_count = 0

    for filing in filings:

        accession_number = filing["accession_number"]

        try:

            # Check whether paragraphs have already been extracted
            existing_paragraphs = paragraphs_collection.find_one(
                {"accession_number": accession_number}
            )

            if existing_paragraphs is not None:

                print(
                    "ALREADY EXTRACTED:",
                    filing.get("company_name"),
                    filing.get("year")
                )

                skipped_count += 1
                continue

            print(
                "EXTRACTING:",
                filing.get("company_name"),
                filing.get("year")
            )

            # Get the cleaned filing text from MongoDB
            filing_text = filing.get("text", "")

            if not filing_text:
                raise ValueError("Filing text is empty or missing.")

            # Split the filing into paragraphs
            paragraphs = split_into_paragraphs(filing_text)

            if not paragraphs:
                raise ValueError("No paragraphs could be extracted.")

            # Prepare paragraph documents
            paragraph_documents = []

            paragraph_number = 0

            for paragraph in paragraphs:

                paragraph_number += 1

                paragraph_document = {
                    "cik": filing["cik"],
                    "company_name": filing["company_name"],
                    "accession_number": accession_number,
                    "year": filing["year"],
                    "paragraph_number": paragraph_number,
                    "text": paragraph,
                    "source_url": filing["source_url"],
                    "extracted_at": datetime.now(timezone.utc).isoformat()
                }

                paragraph_documents.append(paragraph_document)

            # Store all paragraphs for this filing
            paragraphs_collection.insert_many(paragraph_documents)

            print(
                "PARAGRAPHS EXTRACTED:",
                paragraph_number,
                "FOR:",
                filing.get("company_name"),
                filing.get("year")
            )

            processed_count += 1

        except Exception as error:

            failed_count += 1

            print(
                "ERROR EXTRACTING:",
                accession_number,
                error
            )

    # Display the final summary
    print("\n---- PARAGRAPHS EXTRACTED SUMMARY ----")

    print("FILINGS PROCESSED:", processed_count)
    print("FILINGS SKIPPED:", skipped_count)
    print("FILINGS FAILED:", failed_count)

    print("--------------------------------------")
    print("10-K TEXT EXTRACTION COMPLETED.")


if __name__ == "__main__":
    main()

