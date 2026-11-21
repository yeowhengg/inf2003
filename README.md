# Disease Wiki (INF2003 Group 73)

Minimal, framework-free wiki frontend with a **single FastAPI server**, PostgreSQL disease information, and MongoDB WHO observations. Disease search and reference imports use Python's standard library. No npm packages or frontend build step are required.

There are two ways to run it:

- **With Docker (quickest):** one script starts PostgreSQL, MongoDB and the wiki, and imports the data. See [Quick start with Docker](#quick-start-with-docker).
- **Without Docker:** run the server with Python against PostgreSQL and MongoDB servers you install yourself. See [Setup without Docker](#setup-without-docker).

## Quick start with Docker

1. Install Docker and make sure it is running (see [Prerequisites](#prerequisites)).
2. From the project root, run:

```bash
./start.sh
```

The first run unzips the two database exports from `sql.zip` into `sql/` and `nosql/`, imports them, and takes about a minute; later runs take a few seconds. Then open http://localhost:7777/wiki. Stop with `docker compose down`; the data is kept.

`start.sh` is a bash script: on Windows use WSL or Git Bash, or the two commands under [The Docker commands](#the-docker-commands). Details are in the [Docker](#docker) section.

## Folder structure

```text
project/
├── start.sh                     # Starts the wiki in Docker; imports data on first run
├── sql.zip                      # The two database exports; start.sh unzips them
├── compose.yaml                 # Docker services: backend, postgres, mongo, watchdog
├── backend/
│   ├── main.py                  # Single FastAPI server for website and APIs
│   ├── import_disease.py        # Disease Ontology / MedlinePlus reference imports
│   ├── Dockerfile               # Image for the backend and the data import
│   ├── database/
│   │   ├── db.py                # PostgreSQL connection / SQLAlchemy
│   │   └── observations.py      # MongoDB aggregation and metadata
│   ├── models/disease_model.py
│   ├── routers/data.py
│   ├── schemas/disease_schema.py
│   └── requirements.txt
├── docker/
│   └── import_data.py           # One-time import of the exports into Docker databases
├── frontend/
│   ├── index.html
│   ├── app.js
│   └── styles.css
├── nosql/
│   └── disease_wiki.observations.json
├── sql/
│   └── disease_wiki.sql
├── tests/                       # unittest checks; Docker tests are opt-in
├── .gitignore
└── README.md
```

The original ETL scripts and database exports are preserved. `tests/` contains the automated checks, which `./run_tests.sh` runs against the Docker databases using Python's built-in unittest module.

## Setup without Docker

Requires Python 3.10+, PostgreSQL with the original `disease_wiki` tables and records imported, and MongoDB with the observation collection imported (see below). Database servers are separate prerequisites; running FastAPI does not install/start the database services.

The exports are in `sql.zip` in the project root. Without Docker, extract them yourself to `sql/disease_wiki.sql` and `nosql/disease_wiki.observations.json`, the paths the import steps below use.

From `project/` (Linux, Ubuntu, WSL, macOS):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
```

Windows PowerShell: `py -m venv .venv`; then `.\.venv\Scripts\Activate.ps1`; then `python -m pip install -r backend/requirements.txt`.

### One-time database setup

For an existing database, run `python backend/setup_db.py` once before starting
this version (`./start.sh` runs it for you in Docker). It is safe to repeat and
never imports, changes or deletes records. It adds:

- the two recovery tables for unfinished MongoDB cleanup;
- case-insensitive unique indexes on symptom and transmission names, so “Fever”
  and “fever” cannot both exist;
- CHECK constraints that limit `disease_indicators.relationship` and
  `relationship_type` to the project's vocabulary (or NULL);
- the `disease_summary` view, which counts each disease's symptoms, transmission
  methods, WHO indicators and mortality indicators, and which the home page reads;
- a `$jsonSchema` validator on the MongoDB `observations` collection, which
  rejects documents without a valid DOID, indicator, location, year (1900–2100)
  or numeric value, while optional WHO fields stay free.

If existing data breaks a rule (for example, two names that differ only in
capitalisation), that rule is skipped, the conflicting values are printed and the
command exits with status 1; merge the values and run it again. Use the existing
database credentials (or your DATABASE_URL and MONGODB_URI); no Docker or replica
set is needed.

### One command to start the wiki

**From the `project/` directory**, with the virtual environment activated and databases ready:

```bash
python backend/main.py
```

This starts the frontend **and** API at `http://127.0.0.1:7777/wiki`. FastAPI documentation: `http://127.0.0.1:7777/docs`. No separate frontend command/build step, no Compose, and no `cd backend` needed. Stop with Ctrl+C.

## Find and import a disease

1. Open **All diseases** and search a disease name.
2. Expand **Find and add a disease**, then search Disease Ontology.
3. Review a matching name, DOID, definition and source link; select **Import this disease**.
4. Follow **View disease** to the saved reference page.

The backend re-fetches the selected DOID and inserts the disease and its information into PostgreSQL in one transaction. `UNIQUE(doid)` prevents duplicate imports; existing reference content is preserved. The optional MedlinePlus lookup accepts only an exact topic title or alternate-title match and extracts available reference sections. Missing sections remain empty. No clinical information is generated.

WHO statistics are downloaded directly from WHO's Global Health Observatory OData API. Historical measurements are displayed as tables. Disease-to-indicator links come from existing mappings or an indicator explicitly selected by the user.

Live imports require outbound HTTPS to EMBL-EBI OLS, MedlinePlus and `ghoapi.azureedge.net` (WHO). They use standard-library HTTP requests with timeouts. The root `requirements.txt` remains for the original ETL scripts; website dependencies are in `backend/requirements.txt`.

Run the tests from the project root:

```bash
./run_tests.sh
```

The script starts the Docker databases, creates the PostgreSQL database
`disease_wiki_test` on its first run, and runs every test inside the Compose
network against the real PostgreSQL and MongoDB servers. The tests use only
`disease_wiki_test`: each test works in its own temporary PostgreSQL schema or
MongoDB collection (or both), removed when it finishes, so the wiki's
`disease_wiki` data is never touched. Add `-v` to list each test, or `-p` to
choose files, for example `./run_tests.sh -p 'test_mongo_etl.py'`.

Without Docker, point the tests at your own servers and run unittest directly:

```bash
export TEST_DATABASE_URL='postgresql+psycopg2://USER:PASSWORD@127.0.0.1:5432/disease_wiki_test'
export TEST_MONGODB_URI='mongodb://127.0.0.1:27017'
python -m unittest discover -s tests -v
```

`TEST_DATABASE_URL` must name an existing PostgreSQL database whose name ends in
`_test`; the MongoDB tests use the `disease_wiki_test` database on that server.
A test whose variable is not set is skipped.

| File | What it covers | Tests |
| --- | --- | --- |
| `test_postgres_crud.py` | PostgreSQL CRUD: importing a disease, searching and filtering the catalogue (including the `EXISTS` mortality filter), editing a disease and its links, and deleting a disease or one of its WHO indicators | 11 |
| `test_mongo_etl.py` | MongoDB and the WHO ETL: the website's WHO import into both databases, repeated imports and WHO revisions, validation before any write, live rows replacing the legacy snapshot, and repeated measurement keys flagged as ambiguous | 7 |
| `test_consistency.py` | ACID and consistency between the two databases: PostgreSQL rollback and row locks, journalled MongoDB writes, and recovery when one database fails part-way through | 7 |
| `test_database_rules.py` | Integrity constraints and the view: case-insensitive unique names, the CHECK constraints, the `disease_summary` view, `setup_db.py` and the MongoDB validator | 6 |

The two Docker test files are skipped unless enabled, so a passing run ends with
`OK (skipped=4)`; see [Docker tests](#docker-tests).

To watch the consistency checks step by step, run:

```bash
./run_tests.sh -v -p 'test_consistency.py'
```

The tests print each action and the values they observed. `[REAL PostgreSQL]`
and `[REAL MongoDB]` mark steps on the running servers, such as a row lock
blocking a second connection or a journalled write. `[SIMULATED FAILURE]` marks
steps where the test injects a fault, such as a MongoDB call that fails or an
indicator deleted part-way through an import, and then checks the recovery.
Verified messages are printed after the corresponding assertions pass. The final
unittest result still determines whether the whole test passed. Reconnect checks
do not test server crash recovery; the [Docker tests](#docker-tests) do.

## Edit and delete diseases

### Transaction safety (ACID scope)

PostgreSQL edits retain their existing commit/rollback transactions. Writes to
the same disease acquire a PostgreSQL row lock, and errors leaving a request
explicitly roll back unfinished SQL changes. During WHO observation writes the
backend rechecks the saved links and holds the disease row lock, preventing a
concurrent website deletion from being followed by stale observation inserts.

MongoDB writes require majority acknowledgement and journal confirmation,
with a ten-second timeout per database operation. Each observation update is
atomic; a whole multi-document import is not one transaction. Stable WHO IDs
allow a partial live import to be retried. Keep PostgreSQL's normal durability
settings (`fsync=on`, `synchronous_commit=on`). These settings are not changed by
the application.

PostgreSQL and MongoDB still commit separately. Disease deletion saves a durable
cleanup marker in the same SQL transaction as the deletion. Pending work appears
on Home/All diseases after reload, and reimporting its DOID is blocked until
cleanup succeeds. This is recoverable cross-database processing, not a single
ACID transaction across both stores. Run standalone CSV ETL as a maintenance task,
without simultaneous website imports or deletions; it does not use SQL row locks.

Every disease page has **Edit disease** and **Delete disease** buttons.

**Edit disease** changes the name, definition, causes, diagnosis, treatment, prevention, symptoms and transmission links. Enter symptoms and transmission methods one per line. Blank reference sections clear those fields; blank lists remove the disease's links. Changed reference sections are attributed to **Edited locally**. The DOID remains fixed because it identifies the same disease in both databases. Save refreshes the page; Cancel discards the form.

**Delete disease** opens a confirmation explaining the records to be removed. Confirming deletes the PostgreSQL disease and its owned records through the existing cascading foreign keys, then removes MongoDB observations for its exact DOID. Shared symptom, transmission and WHO indicator definitions remain available to other diseases. MongoDB must be reachable before the deletion starts. If statistics cleanup fails after PostgreSQL commits, the result explicitly reports the partial deletion and offers **Retry statistics cleanup**; that retry refuses to clean a DOID attached to a newly created disease at another ID.

The API supports partial updates with `PATCH /api/diseases/{id}`, for example:

```json
{"name":"Updated disease name","definition":"A locally edited definition.","symptoms":["Fever","Cough"]}
```

Omitted fields are preserved. Use `null` to clear a reference section and `[]` to clear symptoms or transmission links. Names must be non-empty; unknown fields and attempts to change the DOID are rejected. Deletion uses `DELETE /api/diseases/{id}?doid=DOID:123` with the displayed disease's exact DOID. The response includes `cleanup_pending` and `observations_deleted`; repeating the same request can complete pending cleanup.

Under **Linked WHO indicators**, each entry has **Delete indicator** with Confirm and Cancel. This removes that disease's indicator association and all its observations for the exact DOID/indicator pair. Other diseases' links and statistics are preserved. The catalogue entry itself is removed when its last disease link is deleted. The page refreshes its indicator list and statistical coverage after removal.

Removed indicators stay excluded from the website's default statistics downloads, even if the original CSV maps them. To restore one, explicitly select it through **Find a WHO indicator**. If MongoDB cleanup fails after the SQL change, **Pending indicator cleanup** retains a retry button across reloads; finish cleanup before restoring the indicator. The feature uses a small `disease_indicator_exclusions` table, created automatically on first deletion/import on existing installations (the application's SQL role needs permission to create it). No database dump restore is needed.

The API is `DELETE /api/diseases/{id}/indicators/{indicator_code}`. It returns `cleanup_pending` and `observations_deleted`, and the same request retries pending cleanup. Disease details include `pending_indicator_cleanup` for the UI.

## Download and import WHO statistics

Open a disease page and select **Download and import WHO statistics** under **Statistics and data coverage**:

1. The backend reads that exact disease's existing PostgreSQL mappings and reviewed associations in `data/final_mappings.csv`.
2. `ETL/download_who.py` verifies each indicator against WHO's official catalogue, downloads every page of its observations, and preserves source IDs, population dimensions, source URLs and UTC download timestamps.
3. After download and validation, the backend saves missing indicator links to PostgreSQL and imports the downloaded observations into MongoDB's `disease_wiki.observations` collection (or your configured database/collection).

If a disease has no mapping, expand **Find a WHO indicator**, search its name or an indicator code, review the official result, and select **Download and import**. This explicit selection saves a reusable disease–indicator link in PostgreSQL; there is no need to edit a CSV. Search results are candidates, not automatically approved associations. WHO may not publish an indicator for every disease.

The website passes downloaded rows directly through the shared preparation/import functions; it does not read `data/who_statistics.csv` or write a shared intermediate file. A failed WHO download is reported and never replaced with reconstructed snapshot data. If MongoDB fails after the SQL transaction commits, saved links remain and importing again is safe. A partial MongoDB write can be completed by retrying.

Live download and MongoDB import from the project root, using reviewed CSV mappings:

```bash
python ETL/download_who.py --doid DOID:1612
```

This saves a validated `data/who_live_observations.csv` and imports it into the configured MongoDB collection. Add `--download-only` to save without database writes; omit `--doid` to download all reviewed indicators (potentially slow). Website-only links saved in PostgreSQL are used by the website; this standalone command uses the CSV mappings. No new runtime dependency is needed.

Downloaded rows use stable WHO observation IDs: repeated imports refresh source values rather than duplicate them. Source population dimensions remain separate. Legacy snapshot documents are retained; queries prefer live WHO rows for a disease/indicator once available, avoiding double-counting the snapshot. Multiple populations sharing an indicator/place/year are still flagged as ambiguous in the current measurement table rather than averaged. Rows with unsupported years/locations are reported as skipped; missing numeric values remain missing and are excluded from numeric queries.

Official API documentation: https://www.who.int/data/gho/info/gho-odata-api. WHO marks this GHO interface as legacy and announces migration at https://www.who.int/data/gho/legacy. The field adapter is isolated in `ETL/download_who.py`; incompatible WHO schema changes fail explicitly instead of importing mislabelled data.

The reconstructed snapshot remains available for offline use. It contains 118 mappings and 226,139 distinct observations, reproducing the original 251,775 disease-linked records. These files are not fresh downloads. See `data/README.md` for provenance. The original offline commands remain:

```bash
python ETL/prepare_mdb.py --doid DOID:1612
python ETL/import_mdb.py
```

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

After the import, `python backend/setup_db.py` adds the collection's `$jsonSchema` validator (see [One-time database setup](#one-time-database-setup)).

### D. Verify the collection

```bash
mongosh 'mongodb://127.0.0.1:27017/disease_wiki' --quiet --eval 'print("Documents:", db.observations.countDocuments({})); print("Malaria:", db.observations.countDocuments({doid:"DOID:12365"})); printjson(db.observations.getIndexes())'
```

Expected initial imported counts: `251775` documents overall and `5732` with malaria DOID. This verifies the import, not that all values are valid or comparable.

When MongoDB is on a different host or requires authentication, configure `MONGODB_URI` and optionally `MONGODB_DATABASE` (default: `disease_wiki`) and `MONGODB_COLLECTION` (default: `observations`) in the server terminal. The server attempts localhost MongoDB automatically by default. If unavailable, the MongoDB API returns HTTP 503; PostgreSQL disease pages still work.

## Functionality and REST API

- `/api/diseases/discover?q=asthma` — external disease matches and a definition preview
- `POST /api/diseases/import` — body: `{"doid":"DOID:2841","include_medline":true}`; import reference information
- `POST /api/diseases/{id}/import-statistics` — download WHO observations for saved mappings, or supply `{"indicator_code":"CODE"}` to link and download a reviewed selection
- `/api/diseases/{id}/who-indicators?q=malaria` — search WHO's official indicator catalogue
- `/api/diseases/top` — ten curated examples (not ranked by mortality)
- `/api/diseases` — search, alphabetical browse, pagination and filter
- `/api/diseases/{id}` — disease details using relational joins
- `PATCH /api/diseases/{id}` — update local disease content and symptom/transmission links
- `DELETE /api/diseases/{id}?doid=DOID:123` — delete the disease and linked records, or retry statistics cleanup
- `DELETE /api/diseases/{id}/indicators/{indicator_code}` — remove one disease's WHO indicator and observations, or retry its cleanup
- `/api/diseases/coverage?doid=DOID:12365` — batched MongoDB summary
- `/api/diseases/{id}/metadata` — MongoDB observation counts, indicators, regions/locations, years
- `/api/diseases/{id}/statistics` — filtered WHO measurements (indicator, scope, place, year)
- `/api/diseases/{id}/trends` — yearly values for one indicator and location
- `/api/diseases/{id}/quality` — missing values and repeated dimension groups
- `/api/diseases/{id}/observations` — bounded raw data

The frontend uses the same origin as FastAPI. WHO observations with invalid values are excluded from numeric aggregations. When multiple observations share the same indicator, location and year, those points are flagged *ambiguous* rather than averaged. The top ten on the homepage are *featured*, not a scientifically comparable mortality ranking.

## Docker

### Prerequisites

Install Docker for your platform and make sure it is running before starting the backend.

| Platform | Required setup | Terminal to use |
| --- | --- | --- |
| macOS | Install [Docker Desktop for Mac](https://docs.docker.com/desktop/setup/install/mac-install/), choosing the installer for Apple silicon or Intel. Open Docker Desktop and wait for the engine to start. | Terminal |
| Windows | Install [Docker Desktop for Windows](https://docs.docker.com/desktop/setup/install/windows-install/) with the WSL 2 backend. Start Docker Desktop and use Linux containers for this project. | PowerShell or Command Prompt |
| WSL 2 | Install Docker Desktop on Windows. In **Settings > Resources > WSL Integration**, enable your Linux distribution and apply the changes. See the [WSL setup guide](https://docs.docker.com/desktop/features/wsl/). | Your WSL terminal, such as Ubuntu |
| Linux | Follow the [Docker Engine installation guide](https://docs.docker.com/engine/install/) for your distribution, including the Docker Compose plugin. Make sure the Docker service is running. | Your Linux terminal |

Verify that Docker and Compose are available:

```bash
docker version
docker compose version
```

### Running with Docker

Run the startup script from the project root. It unzips the two exports from
`sql.zip`, which is in the repository, to these paths (the unzipped files are
Git-ignored); an export already at its path is kept.

- `sql/disease_wiki.sql`
- `nosql/disease_wiki.observations.json`

```bash
./start.sh
```

`start.sh` starts the databases, imports the exports if the databases are empty
(60 diseases and 251,775 observations, about a minute), adds any missing database
rules (see [One-time database setup](#one-time-database-setup)), then starts the
wiki at http://localhost:7777/wiki. Run it again any time to start the wiki;
existing data is kept and not refreshed from the exports.

It is a bash script and needs `unzip` (on Ubuntu or WSL: `sudo apt install unzip`).
On Windows, run it from WSL or Git Bash, or use the two Docker commands below
from PowerShell.

**Coming from the earlier replica setup?** Pull, then run `./start.sh`. It removes
that setup's containers and imports the data into the new databases. The old
data volumes are left in place and are no longer used, so edits made in the old
setup are not carried over; the script prints the command that deletes them.

#### The Docker commands

Run these from the project root, where `compose.yaml` is located. All services
belong to the `inf2003` Compose project. These commands do not unzip `sql.zip`:
if you are not using `start.sh`, first extract the two exports to
`sql/disease_wiki.sql` and `nosql/disease_wiki.observations.json`.

```bash
docker compose run --rm --build data-import   # first run: import into empty databases
docker compose up -d --build --wait           # start the wiki
docker compose ps
docker compose logs -f backend
docker compose down                           # stop; named volumes keep the data
docker compose down -v                        # stop and delete the data
```

Run the import while the backend is stopped. It only fills empty databases; if
it stops partway, fix the cause and run it again.

```bash
docker compose exec postgres psql -U 2003 -d disease_wiki -c "SELECT count(*) FROM diseases;"
docker compose exec mongo mongosh disease_wiki --quiet --eval 'print(db.observations.countDocuments({}))'
```

#### Services

- `backend`: the FastAPI server for the website and the API, published on
  `127.0.0.1:7777`.
- `postgres`: one PostgreSQL 18 server holding the reference data.
- `mongo`: one MongoDB 8.0 server holding the WHO observations.
- `watchdog` (container `inf2003-healthcheck`): restarts a container that is
  running but unhealthy.

Each database has its own named volume, and database ports are internal to the
Compose network.

#### Durability and recovery

There is one copy of each database and no replication or failover.

- **Committed data survives a crash.** PostgreSQL writes every commit to its
  write-ahead log before confirming it (`fsync=on`, `synchronous_commit=on`, the
  defaults) and replays that log after a crash, discarding unfinished
  transactions. MongoDB confirms the application's writes only once they are in
  its journal (`w: "majority", j: true`) and recovers from it.
- **A crashed server is restarted.** `restart: unless-stopped` makes Docker start
  a container again when its process exits. In the crash test below each
  database answered again in about a second.
- **A hung server is restarted.** Docker does not restart a container whose
  process is still running, so the watchdog restarts any container whose health
  check keeps failing. In the test below a frozen database answered again about
  30 to 65 s later; the longer time is for a server that had only just started,
  because failed checks in its first 30 s are not counted.
  The watchdog mounts `/var/run/docker.sock`, which gives it control of the
  Docker engine; `docker compose stop watchdog` turns it off.

The backend reconnects by itself. While a database is down, requests that need it
fail. A lost volume or a lost machine loses the data. Transaction safety is as
described under [Transaction safety (ACID scope)](#transaction-safety-acid-scope).

#### Docker tests

Both need the stack running with the data imported, and only Python's standard
library and the Docker CLI on the host. They are skipped unless their variable is
set (in PowerShell: `$env:RUN_DOCKER_TESTS = '1'`, then the `python` command).

```bash
RUN_DOCKER_TESTS=1 python3 -m unittest discover -s tests -p 'test_docker_setup.py' -v
RUN_DOCKER_CRASH_TESTS=1 python3 -m unittest discover -s tests -p 'test_docker_durability.py' -v
```

- The first checks that the wiki serves imported data from both databases. It
  changes nothing.
- The second kills each database server with SIGKILL, waits for Docker to restart
  it, and checks that a saved record is still there, that PostgreSQL discarded an
  unfinished transaction, and that the wiki works again without a backend
  restart. Each database is down for about a second. It then freezes each
  server with SIGSTOP and checks that the watchdog restarts it, which takes
  about a minute per database. It writes only to its own temporary schema and
  collection, and it sends the signals from a short-lived privileged helper
  container.

Wiki: http://localhost:7777/wiki

API docs: http://localhost:7777/docs
