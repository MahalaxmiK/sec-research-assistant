# SEC Research Assistant

## What it does

A question-and-answer tool over SEC filings. It is meant to cite the filing behind every answer, or say it cannot answer. See [PRINCIPLES.md](PRINCIPLES.md) for the rules it follows.

**Status:** early setup. The database and the filing download script exist so far. It can't answer questions yet.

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

## Design choices

- Postgres version is pinned to 17. A new major Postgres version can't read data files made by an older one. If the image jumped versions on its own, the container could fail to start or mismatch the existing data. Pinning means I choose when to upgrade.
- The database port is limited to my own computer (127.0.0.1). The local password is weak on purpose, so I don't let other devices on my network reach the database. This is a safety step against attacks from the network.
- Rules come first. PRINCIPLES.md was written before any code, so every later choice follows the same rules (cite or abstain, no investment advice, measure before claiming).
- Fetch script follows SEC fair-access rules: a declared User-Agent from .env, a 0.5-second pause between requests (well under the 10 per second limit), and a stop on any error.
- Files are saved under a temporary name and renamed when complete, so a failed run leaves no half-written files.

## What I cut and why

- Investment advice. Filings can't show what suits a particular person, and advice can carry legal duties. The tool only reports what filings say.
- Live stock prices. They are not in the filings, and the tool is about what companies report.
- A fancy front end. I'd rather spend my time on accurate, cited answers and testing than on screens.

(More to add as I build. Kafka's query.events is the first thing I'll cut if time runs short.)
