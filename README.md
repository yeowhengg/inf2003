# Disease Wiki (INF2003 Group 73)

Minimal, framework-free wiki frontend with a **single FastAPI server**, PostgreSQL disease information, and MongoDB WHO observations. Disease search and reference imports use Python's standard library. No npm packages, frontend build step, containers, or Docker Compose are required.

## Folder structure

```text
project/
├── backend/
│   ├── main.py                  # Single FastAPI server for website and APIs
│   ├── import_disease.py        # Disease Ontology / MedlinePlus reference imports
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

The original ETL scripts and database exports are preserved. `tests/test_import.py` contains focused checks using Python's built-in unittest module.

## First-time application setup

Requires Python 3.10+, PostgreSQL with the original `disease_wiki` tables and records imported, and MongoDB with the observation collection imported (see below). Database servers are separate prerequisites; running FastAPI does not install/start the database services.

From `project/` (Linux, Ubuntu, WSL, macOS):

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r backend/requirements.txt
```

Windows PowerShell: `py -m venv .venv`; then `.\.venv\Scripts\Activate.ps1`; then `python -m pip install -r backend/requirements.txt`.

### One-time recovery-table setup

For an existing database, run `python backend/setup_db.py` once before starting
this version. It adds the small indicator/disease cleanup tables without
replacing tables or importing/deleting existing records. Use the existing
database credentials (or your DATABASE_URL); no Docker or replica set is needed.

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

Run the focused checks from the project root:

```bash
python -m unittest discover -s tests -v
```

The checks use an in-memory database and mocked source responses, leaving your populated databases untouched.

Optional real-engine ACID checks run when `TEST_DATABASE_URL` points to an
existing PostgreSQL database ending in `_test` and/or `TEST_MONGODB_URI` points
to your test MongoDB server. Rerun the same unittest command. PostgreSQL checks
use a temporary, uniquely named schema; MongoDB checks use a unique collection
in `disease_wiki_test`. Only those test objects are removed afterwards. Without
these variables the two live checks are skipped.

To watch the ACID checks step by step, run:

```bash
python -u -m unittest discover -s tests -p 'test_acid*.py' -v
```

The tests print the action and observed values. `[OFFLINE: simulated failures]`
uses temporary SQLite data and simulated services; `[REAL PostgreSQL]` and
`[REAL MongoDB]` identify the optional running-database checks. Verified messages
are printed after the corresponding assertions pass. The final unittest result
still determines whether the whole test passed. Reconnect checks do not test
server crash recovery.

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

### Docker Commands
Run these commands from the project root, where `compose.yaml` is located.
All services belong to the `inf2003` Compose project.

#### First-time database import

Place the team's original exports at these paths (they are Git-ignored):

- `sql/disease_wiki.sql`
- `nosql/disease_wiki.observations.json`

```bash
docker compose build backend
docker compose up -d --wait --wait-timeout 360 postgres-replica mongo-replication-init
docker compose stop backend
docker compose run --rm data-import
docker compose up -d backend
```

The `data-import` service is a one-time setup command, excluded from ordinary
`docker compose up` by its `setup` profile. It mounts both exports read-only;
they are not baked into the backend image.

For an empty PostgreSQL database, it removes the original dump's database
drop/create/reconnect commands and ownership statements in memory. Tables,
constraints and data are imported into the already-created `disease_wiki`
database in one transaction, owned by `2003`. This avoids the Windows locale
and preserves the original file. It then adds the application's recovery tables.

MongoDB documents are loaded into a uniquely named staging collection. After
the complete file and indexes are loaded, the collection is renamed to
`disease_wiki.observations` without replacing an existing collection. The original
export contains 251,775 documents. The compound disease/indicator/location/year
index is non-unique because repeated dimension combinations exist in the source.

Rerunning setup preserves an existing complete SQL schema and a populated MongoDB
collection, and ensures the recovery tables and MongoDB indexes exist. It does
not refresh existing data from the exports. An incomplete SQL schema or an
existing empty MongoDB target collection requires manual inspection. Keep the
backend stopped during import. PostgreSQL and MongoDB import separately; if the
second step fails, fix the cause and rerun the setup command. No database volume
needs to be deleted.

#### Normal startup and verification

```bash
docker compose up -d --build --wait --wait-timeout 360
docker compose ps
docker compose logs -f backend
```

```bash
docker compose exec postgres-primary psql -U 2003 -d disease_wiki -c "SELECT count(*) FROM diseases;"
docker compose exec mongo1 mongosh 'mongodb://mongo1:27017,mongo2:27017,mongo3:27017/disease_wiki?replicaSet=rs0' --quiet --eval 'print(db.observations.countDocuments({}))'
```

#### Automated replication

Normal startup creates seven long-running services: `backend`, `postgres-primary`,
`postgres-replica`, `mongo1`, `mongo2`, `mongo3`, and `watchdog`. Two short-lived
setup services also appear in Docker Desktop; **Exited (0)** is their successful
final state.

- `postgres-replication-init` connects to the running primary and creates/updates
  the `replicator` login and `wiki_replica` physical replication slot. This works
  on existing volumes as well as fresh ones; it does not depend on initdb scripts.
- `postgres-replica` takes a base backup only when its own data directory is empty,
  then streams WAL from the primary. It runs with the primary's exact server
  settings and `pg_hba.conf` (one shared command in `compose.yaml`). The primary's
  data volume is never copied over or cleared by setup.
- On startup, an existing standby is checked against the primary. If the primary
  was re-initialised (for example, its volume was deleted) or the slot lost WAL the
  standby needed, the old copy is moved to
  `/var/lib/postgresql/18/stale-replica-<timestamp>` in the replica volume and a
  fresh clone is taken automatically. Delete those directories once unneeded:
  `docker compose exec postgres-replica sh -c 'rm -rf /var/lib/postgresql/18/stale-replica-*'`.
- `mongo-replication-init` initializes `rs0` from the existing `mongo1` data, adds
  missing members one at a time, and waits for synchronization. Existing replica
  sets are preserved, including an elected primary on `mongo2` or `mongo3`; setup
  never forces a reconfiguration or removes members.
- The backend and importer wait for MongoDB initialization. The replica-set URI
  lets their driver discover the current MongoDB primary automatically.

Each database member has its own named volume. Database ports are internal to
the Compose network. MongoDB members retain the Linux kernel allocator workaround
used by this local Docker Desktop setup.

Run the repeatable integration check after startup:

```bash
docker compose run --rm --no-deps data-import python /setup/verify_replication.py
```

It creates unique temporary SQL/MongoDB test objects, verifies insert and delete
propagation, confirms replicas reject writes, compares imported record counts,
and removes its test objects. It does not alter disease or observation records.

The Docker integration suite in `tests/test_docker_setup.py` also checks service
health, successful bootstrap exits, and the wiki's access to imported data:

```bash
RUN_DOCKER_TESTS=1 python3 -m unittest discover -s tests -p 'test_docker_setup.py' -v
```

For PowerShell, set `$env:RUN_DOCKER_TESTS = '1'`, then run
`python -m unittest discover -s tests -p 'test_docker_setup.py' -v`.
Start the stack and import data before running these tests. They require only
Python's standard library and the Docker CLI on the host; database checks run
inside the existing image. They skip during ordinary test discovery unless
`RUN_DOCKER_TESTS=1` is set. When enabled, missing/unhealthy services fail the test
rather than being skipped. The tests do not start/stop services or reset data.

Inspect replication directly:

```bash
docker compose exec postgres-primary psql -U 2003 -d disease_wiki -c "SELECT application_name, state, sync_state FROM pg_stat_replication;"
docker compose exec postgres-replica psql -U 2003 -d disease_wiki -c "SELECT pg_is_in_recovery(), count(*) FROM diseases;"
docker compose exec mongo1 mongosh 'mongodb://mongo1:27017,mongo2:27017,mongo3:27017/?replicaSet=rs0' --quiet --eval 'printjson(rs.status().members.map(m => ({name:m.name,state:m.stateStr})))'
```

PostgreSQL replication is **asynchronous**; acknowledged writes can be lost if the
primary's data is lost before they are replicated. The slot retains at most
approximately 1 GB of WAL (enforced at checkpoints). A standby that falls further
behind stops streaming, and the watchdog restarts it so that it reclones.
MongoDB has automatic elections, and
the application's writes request majority acknowledgement with journaling.
Replication does not create an atomic transaction spanning the two databases.

**Failover (known limitation).** MongoDB elects a new primary by itself, and the
backend follows it. PostgreSQL has no failover:

- While `postgres-primary` is down, every `GET /api/diseases...` endpoint still
  answers from the standby. Imports, edits and deletions fail with HTTP 500.
- Writes work again once the primary is back (`docker compose start postgres-primary`;
  after a crash Docker restarts it). The standby reconnects by itself.
- Do not promote the standby with `pg_promote()`. The backend writes only to
  `postgres-primary`, so writes would still fail; the old primary would return as a
  second writable server holding different data; and a promoted `postgres-replica`
  container refuses to start again.

**Health checks.** `docker compose ps` shows `backend` as healthy once the API is
listening, so `up --wait` returns a usable wiki. That check does not query the
databases. `postgres-replica` is healthy while it is streaming from the primary and
shows unhealthy about 15 s after streaming stops; its first clone has 180 s to
finish. A MongoDB member is healthy as a primary, as a secondary less than 60 s
behind the primary, or while it is still copying its data; a removed or recovering
member, or a secondary further behind, shows unhealthy after about 50 s.

**Watchdog.** Docker Compose reports unhealthy containers but restarts a container
only when its process exits. The `watchdog` service (`docker/watchdog.sh`, shown as
the container `inf2003-healthcheck`) checks every 5 s and restarts unhealthy containers that carry the label
`watchdog.restart`: the backend and all five database members. This covers a server
that hangs while its process keeps running.

- `postgres-replica` is restarted only while `postgres-primary` is healthy, and only
  if it is still unhealthy 20 s later. During a primary outage it is left running,
  because it is serving the reads; once the primary is back it normally reconnects
  by itself. A restart is what makes it reclone after the primary was
  re-initialised or the slot lost WAL (see above).
- The watchdog mounts `/var/run/docker.sock`, which gives that container control
  of the Docker engine. Stop it with `docker compose stop watchdog` to keep an
  unhealthy container untouched while you inspect it.

**Read routing.** Every `GET /api/diseases...` endpoint reads PostgreSQL from the
standby (`DATABASE_READ_URL`) and MongoDB from a secondary (`secondaryPreferred`).
Writes, and reads that lock or validate rows during a write, use the primaries.
Responses carry `X-Database-Read: replica` or `primary` to show which SQL server
answered.

Reads never return data older than the backend's own last write. After each commit
the backend records the primary's WAL position; a standby read waits up to 0.5 s
for `pg_last_wal_replay_lsn()` to reach it, otherwise the request reads the
primary. While the standby stays behind, later reads check it once without
waiting and use the primary until it has caught up. If the standby is unreachable
or is no longer in recovery (it was promoted), reads use the primary for 30 s
before checking it again. If the WAL position could not be read after a commit, the
next read asks the primary for its current position instead.

WAL positions restart when the primary is re-initialised, so the backend records
the primary's system identifier with each position. Once the standby has recloned
from a re-initialised primary, reads return to it without a backend restart. A
standby that still holds the old primary's data is not read after the backend has
written to the new one.

MongoDB reads prefer a secondary only when `replSetGetStatus` shows that every
secondary has applied the last write; otherwise they prefer the primary, so a
lagging secondary does not delay them. That status is refreshed by heartbeats, so
reads also use the primary for up to about 2 s after each write. Both cases use a causally consistent session
carrying the last write's operation time, so whichever member answers has applied
that write. If that operation time could not be read after a write (for example
during an election), the next read asks the primary for its current one. This
tracking is per backend process (one Uvicorn worker here); writes
made outside the API reach the replicas asynchronously.

Use `docker compose down` to stop the project; named volumes retain the data.
`docker compose down -v` deletes those volumes and their imported/edited data.

Wiki: http://localhost:7777/wiki

API docs: http://localhost:7777/docs
