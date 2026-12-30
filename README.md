# SEC Research Assistant

## What it does

A question-and-answer tool over SEC filings. It is meant to cite the filing behind every answer, or say it cannot answer. See [PRINCIPLES.md](PRINCIPLES.md) for the rules it follows.

**Status:** early setup. The database, the filing download script, and the filing parser exist so far. It can't answer questions yet.

## How to run

You need Docker with Compose 2.23.1 or later, and Python 3.

1. Copy your contact details into a `.env` file in the repo root:

   ```sh
   SEC_USER_AGENT="Your Name your-email@example.com"
   ```

   The SEC requires this. `.env` is git-ignored. Never commit it.

2. Start the database:

   ```sh
   docker compose up -d
   ```

   This starts Postgres with pgvector on `localhost:5432`.

3. Download filings:

   ```sh
   python src/ingest/fetch_filings.py
   ```

4. Split the filings into sections:

   ```sh
   python src/ingest/parse_filings.py
   ```

   This reads `data/raw/<ticker>/` and writes one JSON file per filing to `data/processed/<ticker>/`. Each section carries its ticker, form type, filing date, section name, source file name, and the original EDGAR URL.

To stop the database and keep the data:

```sh
docker compose down
```

## Data

Filings come from SEC EDGAR for JPMorgan Chase (JPM) and Allstate (ALL).

- 10-K: yearly report, the main source
- 10-Q: quarterly update
- 8-K: short notice of one event

Amendments (10-K/A) are skipped because they can be partial. Only the main document of each filing is saved; 8-K press-release attachments are not.

### What the parser produces

- 10-K and 10-Q are split by their Item headings (for example Item 1A Risk Factors, Item 7 MD&A). Each 8-K is one section.
- Section counts from the last run: ALL 10-K 25, ALL 10-Q 9, JPM 10-K 29, JPM 10-Q 14.

## Design choices

- Postgres version is pinned to 17. A new major Postgres version can't read data files made by an older one. If the image jumped versions on its own, the container could fail to start or mismatch the existing data. Pinning means I choose when to upgrade.
- The database port is limited to my own computer (127.0.0.1). The local password is weak on purpose, so I don't let other devices on my network reach the database. This is a safety step against attacks from the network.
- Rules come first. PRINCIPLES.md was written before any code, so every later choice follows the same rules (cite or abstain, no investment advice, measure before claiming).
- Fetch script follows SEC fair-access rules: a declared User-Agent from .env, a 0.5-second pause between requests (well under the 10 per second limit), and a stop on any error.
- Files are saved under a temporary name and renamed when complete, so a failed run leaves no half-written files.
- Filings are split by Item headings so each piece keeps its meaning and can be cited by section name.
- The table of contents is skipped so headings are not matched twice.
- The parser prints a warning instead of failing quietly, for example when Risk Factors is missing or one section is too large.
- JPM's 10-K and 10-Q need extra rules because of their annual-report layout, so the parser has JPM-specific handling.
- Signature pages and financial schedules get their own section names so no section is labeled with text that does not belong to it.
- Every section stores its original EDGAR URL, and unsplittable filings are kept whole with a warning.

## What I cut and why

- Investment advice. Filings can't show what suits a particular person, and advice can carry legal duties. The tool only reports what filings say.
- Live stock prices. They are not in the filings, and the tool is about what companies report.
- A fancy front end. I'd rather spend my time on accurate, cited answers and testing than on screens.
- Page headers and page numbers remain in the text. Cleaning them is deferred. A heading at the very bottom of a page can land at the end of the previous section.
- 8-K attachments (press releases) are not parsed.

(More to add as I build. Kafka's query.events is the first thing I'll cut if time runs short.)

## Lessons learned

- Allstate's 10-K "Item 16" section just said "None," but it also held about 19,000 characters of signatures and financial schedules because the text after it was swallowed into it. A search hit from those pages would have been cited as "Item 16," which is wrong. I split it into Signatures and Financial Statement Schedules, and checked the other filings for the same problem (it appeared in all four 10-K and 10-Q filings).
