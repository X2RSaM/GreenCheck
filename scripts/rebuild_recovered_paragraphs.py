
from datetime import datetime, timezone

from greencheck.db import get_db


def split_into_paragraphs(filing_text):
    paragraphs = filing_text.splitlines()
    cleaned_paragraphs = []

    for paragraph in paragraphs:
        paragraph = " ".join(paragraph.split()).strip()

        if paragraph:
            cleaned_paragraphs.append(paragraph)

    return cleaned_paragraphs


def main():
    db = get_db()

    filings_collection = db["filings_raw"]
    paragraphs_collection = db["filing_paragraphs"]

    recovered_accessions = [
        "0000010048-19-000022",
        "0001564590-20-008081",
        "0001437749-21-007143",
        "0001437749-20-005195",
        "0001096906-19-000440",
        "0001140361-20-007405",
        "0001006655-20-000015",
        "0001006655-19-000033",
        "0001437749-20-004434",
        "0001376986-19-000037",
        "0001104659-24-037854",
        "0001104659-23-036055",
        "0001104659-22-037477",
        "0001104659-21-041001",
        "0001047469-20-001707",
        "0001096906-22-001724",
        "0001445866-20-001088",
        "0001104659-24-036700",
        "0001104659-23-033332",
        "0001104659-22-035017",
        "0001104659-21-037131",
        "0001047469-20-001468",
        "0001524769-24-000005",
        "0001524769-23-000006",
        "0001524769-22-000007",
        "0001524769-21-000005",
        "0001524769-20-000010",
        "0001564590-20-008959",
        "0001559432-23-000006",
        "0001565146-23-000013",
        "0001565146-22-000005",
        "0001565146-21-000010",
        "0001565146-20-000005",
        "0001558370-20-001706",
        "0001553350-21-000257",
        "0001553350-20-000267",
        "0001763925-23-000006",
        "0001763925-22-000014",
        "0001763925-21-000006",
        "0001763925-20-000005",
        "0001564590-20-005754"
    ]

    recovered_filings = list(
        filings_collection.find({
            "accession_number": {"$in": recovered_accessions}
        })
    )

    print("TARGET FILINGS FOUND:", len(recovered_filings))

    if len(recovered_filings) != 41:
        print("STOPPING: Expected exactly 41 filings.")
        return

    processed = 0
    failed = 0

    for filing in recovered_filings:
        accession_number = filing["accession_number"]

        try:
            filing_text = filing.get("text", "")

            if not filing_text or len(filing_text) < 1000:
                raise ValueError("Filing text is missing or too short.")

            paragraphs = split_into_paragraphs(filing_text)

            if not paragraphs:
                raise ValueError("No paragraphs extracted.")

            paragraph_documents = []

            for number, paragraph in enumerate(paragraphs, start=1):
                paragraph_documents.append({
                    "cik": filing["cik"],
                    "company_name": filing["company_name"],
                    "accession_number": accession_number,
                    "year": filing["year"],
                    "paragraph_number": number,
                    "text": paragraph,
                    "source_url": filing["source_url"],
                    "extracted_at": datetime.now(timezone.utc).isoformat()
                })

            # Replace only this filing's old paragraph records.
            paragraphs_collection.delete_many({
                "accession_number": accession_number
            })

            paragraphs_collection.insert_many(paragraph_documents)

            processed += 1
            print("REBUILT:", accession_number, "| Paragraphs:", len(paragraph_documents))

        except Exception as error:
            failed += 1
            print("FAILED:", accession_number, error)

    print("\n--- REBUILD SUMMARY ---")
    print("Filings rebuilt:", processed)
    print("Filings failed:", failed)


if __name__ == "__main__":
    main()
