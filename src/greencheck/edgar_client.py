"""Small, polite client for the SEC EDGAR APIs.

SEC fair-access rules:
  * send a User-Agent header with a contact email (set SEC_USER_AGENT in .env)
  * stay under 10 requests per second
"""
import os
import time

import requests
from dotenv import load_dotenv

load_dotenv()

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik10}.json"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json"

PAUSE_SECONDS = 0.12          # ~8 requests/second, safely under the SEC limit
RETRY_STATUS = {429, 500, 502, 503, 504}


class EdgarError(RuntimeError):
    """Raised when a request keeps failing after all retries."""


def _headers():
    agent = os.getenv("SEC_USER_AGENT")
    if not agent or "@" not in agent:
        raise EdgarError("Set SEC_USER_AGENT in .env with your name and email (SEC requirement).")
    return {"User-Agent": agent, "Accept-Encoding": "gzip, deflate"}


def pad_cik(cik):
    """320193 -> '0000320193' (the SEC URLs need 10 digits)."""
    digits = str(cik).strip()
    if not digits.isdigit():
        raise ValueError(f"CIK must be digits only, got {cik!r}")
    return digits.zfill(10)


def fetch_json(url, retries=3, session=None):
    """GET a URL and return the JSON as a dict.

    Returns None for 404 (e.g. a company with no XBRL financial data).
    Retries on rate limits, server errors and timeouts; raises EdgarError if all attempts fail.
    """
    http = session or requests
    last_problem = None
    for attempt in range(1, retries + 1):
        try:
            resp = http.get(url, headers=_headers(), timeout=30)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
            last_problem = f"network error: {exc}"
        else:
            if resp.status_code == 200:
                time.sleep(PAUSE_SECONDS)
                return resp.json()
            if resp.status_code == 404:
                time.sleep(PAUSE_SECONDS)
                return None
            if resp.status_code == 403:
                raise EdgarError("403 Forbidden - check SEC_USER_AGENT in .env (needs a real email).")
            if resp.status_code not in RETRY_STATUS:
                raise EdgarError(f"HTTP {resp.status_code} for {url}")
            last_problem = f"HTTP {resp.status_code}"
        wait = 2 ** attempt                      # 2 s, 4 s, 8 s
        print(f"  ! {last_problem} - retry {attempt}/{retries} in {wait}s")
        time.sleep(wait)
    raise EdgarError(f"Gave up on {url} after {retries} attempts ({last_problem})")


def get_company_list(session=None):
    """Return a list of unique CIKs (10-digit strings) from the SEC ticker file."""
    data = fetch_json(TICKERS_URL, session=session)
    if not data:
        raise EdgarError("SEC company list came back empty.")
    return sorted({pad_cik(row["cik_str"]) for row in data.values()})


if __name__ == "__main__":
    # Quick manual check with Apple
    sub = fetch_json(SUBMISSIONS_URL.format(cik10=pad_cik(320193)))
    print(sub["name"], "| SIC:", sub.get("sic"), sub.get("sicDescription"))