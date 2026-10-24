# Disease Wiki (INF2003 Group 73)

Minimal, framework-free wiki frontend with a **single FastAPI server**, PostgreSQL disease information, and MongoDB WHO observations. This release keeps the original project structure; no demo database, scripts, test suite, containers, or Docker Compose files are included.

## Folder structure

```text
project/
├── backend/
│   ├── main.py                  # Single FastAPI server for website and APIs
│   ├── database/
│   │   ├── db.py                # PostgreSQL connection / SQLAlchemy
│   │   └── observations.py      # MongoDB aggregation and metadata
│   ├── models/disease_model.py
│   ├── routers/data.py
│   ├── schemas/disease_schema.py
│   └── requirements.txt
├── frontend/
│   ├── index.html
│   ├── app.js
│   └── styles.css
├── nosql/
│   └── disease_wiki.observations.json
├── sql/
│   └── disease_wiki.sql
├── .gitignore
└── README.md
```

Each of the original subdirectories retains its short README. The SQL and NoSQL exports are included unchanged. No other top-level folders have been added.

## First-time application setup

Requires Python 3.10+, PostgreSQL with the original `disease_wiki` tables and records imported, and MongoDB with the observation collection imported (see below). Database servers are separate prerequisites; running FastAPI does not install/start the database services.

From `project/` (Linux, Ubuntu, WSL, macOS):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
```

Windows PowerShell: `py -m venv .venv`; then `.\.venv\Scripts\Activate.ps1`; then `python -m pip install -r backend/requirements.txt`.

### One command to start the wiki

**From the `project/` directory**, with the virtual environment activated and databases ready:

```bash
python backend/main.py
```

This starts the frontend **and** API at `http://127.0.0.1:7777/wiki`. FastAPI documentation: `http://127.0.0.1:7777/docs`. No separate frontend command/build step, no Compose, and no `cd backend` needed. Stop with Ctrl+C.

## PostgreSQL (existing relational database)

The default PostgreSQL URL is the original team's local configuration:

```text
postgresql+psycopg2://2003:ilove2003@localhost:5432/disease_wiki
```

If your PostgreSQL connection differs, set `DATABASE_URL` **before** starting the one-command server:

```bash
export DATABASE_URL='postgresql+psycopg2://USER:PASSWORD@127.0.0.1:5432/disease_wiki'
python backend/main.py
```

PowerShell: `$env:DATABASE_URL = 'postgresql+psycopg2://USER:PASSWORD@127.0.0.1:5432/disease_wiki'`.

**Existing populated DB:** Do not import again. The supplied `sql/disease_wiki.sql` is a full dump that contains `DROP DATABASE`, `CREATE DATABASE`, `\connect`, PostgreSQL 18 ownership commands, and a Windows-specific `English_Singapore.949` locale. It is **not** a portable `psql -d disease_wiki -f ...` data-only dump and must be reviewed/adapted before restoring on Linux or older PostgreSQL versions. Importing it as-is can destroy the current database. Do not run the SQL import unless you are setting up a new, disposable database and have reviewed the dump.

## MongoDB: manual setup (no Docker)

MongoDB listens on the local default `mongodb://127.0.0.1:27017`. **No environment variable is needed** for the standard local setup. Requires MongoDB Community Server, `mongosh`, and `mongoimport` (MongoDB Database Tools).

### A0. Install MongoDB on Ubuntu 24.04 (only if not installed)

These commands use MongoDB's official 8.0 Community repository for Ubuntu **24.04 (noble)**, not Ubuntu's unsupported `mongodb` package. On another Ubuntu release, use MongoDB's official OS-specific instructions rather than copying the `noble` repository line.

```bash
sudo apt-get update
sudo apt-get install -y curl gnupg
curl -fsSL https://pgp.mongodb.com/server-8.0.asc | sudo gpg --yes --dearmor -o /usr/share/keyrings/mongodb-server-8.0.gpg
echo "deb [ arch=amd64,arm64 signed-by=/usr/share/keyrings/mongodb-server-8.0.gpg ] https://repo.mongodb.org/apt/ubuntu noble/mongodb-org/8.0 multiverse" | sudo tee /etc/apt/sources.list.d/mongodb-org-8.0.list
sudo apt-get update
sudo apt-get install -y mongodb-org
```

Reference: https://www.mongodb.com/docs/v8.0/tutorial/install-mongodb-on-ubuntu/

### A. Start and verify the service

Ubuntu/other systemd Linux systems (after MongoDB installation):

```bash
sudo systemctl start mongod
sudo systemctl status mongod --no-pager
mongosh --quiet --eval 'db.adminCommand({ping:1})'
```

Optional reboot persistence: `sudo systemctl enable mongod`. If MongoDB is not installed yet, follow the official MongoDB Community installation guide for your operating system. On Ubuntu 24.04, the official MongoDB 8.0 guide supports `noble` (see MongoDB documentation). **Do not use the outdated Ubuntu `mongodb` package.**

Alternative without systemd (e.g. some WSL instances), run this from a *separate terminal*:

```bash
mkdir -p "$HOME/mongo-data"
mongod --dbpath "$HOME/mongo-data" --bind_ip 127.0.0.1 --port 27017
```

Keep that terminal running while using the wiki. Do **not** start both a systemd `mongod` and a manual `mongod` on port 27017.

### B. Import your original WHO data (once)

From the **project root**, with MongoDB running:

```bash
mongoimport --uri 'mongodb://127.0.0.1:27017' \
  --db disease_wiki \
  --collection observations \
  --file nosql/disease_wiki.observations.json \
  --jsonArray
```

The JSON is an array of MongoDB Extended JSON documents and includes `_id` fields. Import **once into an empty collection**. To deliberately replace a previous import, back up your existing Mongo data first, then repeat the command with `--drop` (destructive to the `observations` collection). Avoid repeated imports without reviewing the result.

Windows PowerShell (one line):

```powershell
mongoimport --uri "mongodb://127.0.0.1:27017" --db disease_wiki --collection observations --file nosql/disease_wiki.observations.json --jsonArray
```

### C. Create the query index manually

Run in a terminal:

```bash
mongosh 'mongodb://127.0.0.1:27017/disease_wiki' --quiet --eval 'db.observations.createIndex({doid:1,indicator_code:1,location_type:1,location:1,year:1},{name:"disease_indicator_location_year"})'
```

This is a **non-unique** compound index. The source includes repeated observation dimension keys. Creating the index a second time with the same specification/name is safe.

### D. Verify the collection

```bash
mongosh 'mongodb://127.0.0.1:27017/disease_wiki' --quiet --eval 'print("Documents:", db.observations.countDocuments({})); print("Malaria:", db.observations.countDocuments({doid:"DOID:12365"})); printjson(db.observations.getIndexes())'
```

Expected initial imported counts: `251775` documents overall and `5732` with malaria DOID. This verifies the import, not that all values are valid or comparable.

When MongoDB is on a different host or requires authentication, configure `MONGODB_URI` and optionally `MONGODB_DATABASE` (default: `disease_wiki`) and `MONGODB_COLLECTION` (default: `observations`) in the server terminal. The server attempts localhost MongoDB automatically by default. If unavailable, the MongoDB API returns HTTP 503; PostgreSQL disease pages still work.

## Functionality and REST API

- `/api/diseases/top` — ten curated examples (not ranked by mortality)
- `/api/diseases` — search, alphabetical browse, pagination and filter
- `/api/diseases/{id}` — disease details using relational joins
- `/api/diseases/coverage?doid=DOID:12365` — batched MongoDB summary
- `/api/diseases/{id}/metadata` — MongoDB observation counts, indicators, regions/locations, years
- `/api/diseases/{id}/statistics` — filtered WHO measurements (indicator, scope, place, year)
- `/api/diseases/{id}/trends` — yearly values for one indicator and location
- `/api/diseases/{id}/quality` — missing values and repeated dimension groups
- `/api/diseases/{id}/observations` — bounded raw data

The frontend uses the same origin as FastAPI. WHO observations with invalid values are excluded from numeric aggregations. When multiple observations share the same indicator, location and year, those points are flagged *ambiguous* rather than averaged. The top ten on the homepage are *featured*, not a scientifically comparable mortality ranking.
