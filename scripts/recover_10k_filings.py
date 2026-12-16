
import re
from bs4 import BeautifulSoup
from gridfs import GridFSBucket
from greencheck.db import get_db


def clean_html_to_text(html_content):
    soup = BeautifulSoup(html_content, "html.parser")

    for element in soup(["table", "script", "style"]):
        element.decompose()

    for element in soup.find_all(True):
        if element.has_attr("hidden"):
            element.decompose()
            continue

        style = element.get("style", "").lower().replace(" ", "")

        if "display:none" in style or "visibility:hidden" in style:
            element.decompose()

    body = soup.find("body") or soup

    full_text = body.get_text(separator="\n", strip=True)
    full_text = re.sub(r"\n+", "\n", full_text)

    return full_text


def main():
    db = get_db()

    filings = db["filings_raw"]
    bucket = GridFSBucket(db, bucket_name=" filing_html")

    damaged_filings = list(
        filings.find({"n_chars": {"$lt": 1000}})
    )

    print("Filings to recover:", len(damaged_filings))

    recovered = 0
    failed = 0

    for filing in damaged_filings:
        try:
            html = bucket.open_download_stream(
                filing["html_file_id"]
            ).read().decode("utf-8", errors="replace")

            text = clean_html_to_text(html)

            if len(text) < 1000:
                raise ValueError("Extracted text is still too short")

            filings.update_one(
                {"_id": filing["_id"]},
                {
                    "$set": {
                        "text": text,
                        "n_chars": len(text),
                        "text_truncated": False
                    }
                }
            )

            recovered += 1
            print("RECOVERED:", filing["accession_number"], len(text))

        except Exception as error:
            failed += 1
            print("FAILED:", filing.get("accession_number"), error)

    print("\nRECOVERY SUMMARY")
    print("Recovered:", recovered)
    print("Failed:", failed)


if __name__ == "__main__":
    main()
