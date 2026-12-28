# SEC Research Assistant

## What it does

A question-and-answer tool over SEC filings. It is meant to cite the filing behind every answer, or say it cannot answer. See [PRINCIPLES.md](PRINCIPLES.md) for the rules it follows.

**Status:** early setup. Only the database exists so far.

## How to run

You need Docker with Compose 2.23.1 or later.

```sh
docker compose up -d --wait
```

This starts Postgres with pgvector on `localhost:5432`.

To stop it and keep the data:

```sh
docker compose down
```

## Design choices

- Postgres version is pinned to 17. A new major Postgres version can't read data files made by an older one. If the image jumped versions on its own, the container could fail to start or mismatch the existing data. Pinning means I choose when to upgrade.
- The database port is limited to my own computer (127.0.0.1). The local password is weak on purpose, so I don't let other devices on my network reach the database. This is a safety step against attacks from the network.
- Rules come first. PRINCIPLES.md was written before any code, so every later choice follows the same rules (cite or abstain, no investment advice, measure before claiming).

## What I cut and why

- Investment advice. Filings can't show what suits a particular person, and advice can carry legal duties. The tool only reports what filings say.
- Live stock prices. They are not in the filings, and the tool is about what companies report.
- A fancy front end. I'd rather spend my time on accurate, cited answers and testing than on screens.

(More to add as I build. Kafka's query.events is the first thing I'll cut if time runs short.)
