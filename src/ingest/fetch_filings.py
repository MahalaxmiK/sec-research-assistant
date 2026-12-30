"""Download the latest 10-K, 10-Q and 8-K for JPM and ALL from SEC EDGAR.

Usage: python src/ingest/fetch_filings.py

Needs SEC_USER_AGENT in a .env file in the repo root. Only each filing's main
document is saved, not its exhibits. Its URL goes in a .meta.json file beside it.
Amended filings (such as 10-K/A) are ignored.
"""

import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = ROOT / ".env"
RAW_DIR = ROOT / "data" / "raw"

TICKERS = ["JPM", "ALL"]
FORMS = ["10-K", "10-Q", "8-K"]

# The SEC allows 10 requests per second. This keeps us at 2 or fewer.
PAUSE_SECONDS = 0.5
TIMEOUT_SECONDS = 60


def read_user_agent():
    """Return SEC_USER_AGENT from .env, or exit if it is not usable."""
    value = ""
    if ENV_FILE.exists():
        # utf-8-sig also accepts the invisible marker some Windows editors add.
        for line in ENV_FILE.read_text(encoding="utf-8-sig").splitlines():
            key, _, rest = line.partition("=")
            if key.strip() == "SEC_USER_AGENT":
                value = rest.strip().strip("\"'").strip()
    if not value or "example.com" in value:
        sys.exit(
            "SEC_USER_AGENT is missing, so nothing was downloaded.\n"
            f"Add this line to {ENV_FILE} with your real contact details:\n"
            'SEC_USER_AGENT="Your Name your-email@example.com"'
        )
    return value


def fetch(url, user_agent):
    """Return the bytes at url. Every request goes through here, so all are paced."""
    time.sleep(PAUSE_SECONDS)
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        hint = ""
        if error.code in (403, 429):
            hint = "\nThe SEC refused the request. Check SEC_USER_AGENT and wait before retrying."
        sys.exit(f"HTTP {error.code} from {url}{hint}")
    except OSError as error:  # Covers connection failures and timeouts.
        sys.exit(f"Could not reach {url}: {error}")


def fetch_json(url, user_agent):
    return json.loads(fetch(url, user_agent))


def newest_by_form(table):
    """Return {form: filing} for the newest filing of each form in FORMS.

    The SEC sends a table as parallel lists: one list per column.
    """
    rows = [dict(zip(table, values)) for values in zip(*table.values())]
    found = {}
    for form in FORMS:
        matches = [row for row in rows if row["form"] == form]
        if matches:
            found[form] = max(
                matches, key=lambda row: (row["filingDate"], row["acceptanceDateTime"])
            )
    return found


def find_filings(cik, user_agent):
    """Return {form: filing}, checking older pages only for forms not yet found."""
    base = "https://data.sec.gov/submissions/"
    filings = fetch_json(f"{base}CIK{cik:010d}.json", user_agent)["filings"]
    found = newest_by_form(filings["recent"])
    older_pages = sorted(filings["files"], key=lambda page: page["filingTo"], reverse=True)
    for page in older_pages:
        if len(found) == len(FORMS):
            break
        older = newest_by_form(fetch_json(base + page["name"], user_agent))
        found = {**older, **found}  # Newer results win.
    return found


def save_filing(ticker, cik, filing, user_agent):
    """Download one filing's main document unless it is already saved."""
    accession = filing["accessionNumber"]
    document = filing["primaryDocument"]
    url = (
        "https://www.sec.gov/Archives/edgar/data/"
        f"{cik}/{accession.replace('-', '')}/{document}"
    )
    name = f"{filing['form']}_{filing['filingDate']}_{accession}{Path(document).suffix}"
    path = RAW_DIR / ticker / name

    if path.exists():
        status = "Already saved"
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Write under a temporary name so a failed run never leaves half a filing.
        partial = path.with_name(path.name + ".part")
        partial.write_bytes(fetch(url, user_agent))
        partial.replace(path)
        status = "Saved"

    # The file name alone cannot rebuild the URL, and answers need it to cite.
    details = path.with_suffix(".meta.json")
    partial = details.with_name(details.name + ".part")
    partial.write_text(json.dumps({"source_url": url}, indent=2), encoding="utf-8")
    partial.replace(details)

    size_kb = path.stat().st_size / 1024
    print(f"{status}: {path.relative_to(ROOT)} ({size_kb:,.0f} KB)\n  from {url}")


def main():
    user_agent = read_user_agent()
    companies = fetch_json("https://www.sec.gov/files/company_tickers.json", user_agent)
    ciks = {company["ticker"]: company["cik_str"] for company in companies.values()}

    count = 0
    missing = []
    for ticker in TICKERS:
        if ticker not in ciks:
            missing.append(f"{ticker} (no CIK)")
            continue
        found = find_filings(ciks[ticker], user_agent)
        for form in FORMS:
            if form in found:
                save_filing(ticker, ciks[ticker], found[form], user_agent)
                count += 1
            else:
                missing.append(f"{ticker} {form}")

    print(f"\n{count} filings in {RAW_DIR.relative_to(ROOT)}")
    if missing:
        sys.exit("Not found: " + ", ".join(missing))


if __name__ == "__main__":
    main()
