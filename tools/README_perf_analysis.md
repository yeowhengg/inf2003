# Performance Analyzer — `perf_analysis.py`

Measures real database performance for the Disease Wiki project (INF2003
Group 73) so the report's Performance Analysis section is backed by actual
numbers rather than estimates. It runs against the live databases and prints
paste-ready tables.

## What it measures

| Section | What it shows | Why it matters |
|---|---|---|
| **A** | A MongoDB aggregation timed **with** the compound index vs. **with no data index** (full scan), for a *broad* query (a whole disease) and a *selective* query (one indicator + one year). Also prints `explain` evidence. | Demonstrates when the compound index helps (selective lookups) and when it does not (whole-partition scans). |
| **C** | Latency of the ambiguous-key detection aggregation (`$group` + `$addToSet`). | Evidences an advanced, non-trivial query. |
| **B** | The same question ("which indicators are linked to this disease") answered by a PostgreSQL 3-table join vs. a MongoDB `distinct`. | A fair RDB-vs-NRDB latency comparison at the data-model level. |

## Prerequisites

- The Docker stack is running with data imported:
  ```bash
  docker compose up -d --wait
  ```
  Check: `docker compose ps` should show `backend`, `mongo`, `postgres` as healthy.
- The databases run **inside Docker** and their ports are not published to the
  host, so the script must run **inside the backend container**, which already
  has `pymongo` and `psycopg2` and can reach the `mongo` and `postgres` services.

## How to run

From the project root:

```bash
# 1. Copy the script into the running backend container
docker compose cp tools/perf_analysis.py backend:/tmp/perf_analysis.py

# 2. Run it
docker compose exec backend python /tmp/perf_analysis.py --repeat 7
```

Save Markdown tables for the report (prints to screen and writes the file):

```bash
docker compose exec backend python /tmp/perf_analysis.py --repeat 7 --markdown \
  | tee "reports and rubrics/perf_results.md"
```

## Options

| Flag | Default | Effect |
|---|---|---|
| `--repeat N` | 5 | Runs per measurement; the **median** is reported. Higher N = steadier figures. |
| `--doid DOID:xxxxx` | the DOID with the most documents | Test a specific disease. |
| `--markdown` | off | Emit Markdown-formatted tables instead of aligned text. |

## Reading the output

- **Speedup** in Section A is `full-scan median ÷ indexed median`.
- **`docsExamined`** (from `explain`) is the real evidence: for the selective
  query it drops from 57,627 to ~641, which is why that query is ~25–37× faster
  with the index. The broad query still examines every matching document because
  it legitimately returns a whole disease's rows, so the index barely helps — a
  nuance worth keeping in the report, not hiding.
- Section B values are typically sub-millisecond for both engines; the point is
  data-model fit, not a speed race.

Numbers vary run to run with machine load (e.g. selective speedup has measured
26–37×). Re-run and paste the current table; the pattern is stable even when the
absolute milliseconds shift.

## Safety

The script is **read-only on your data**. For Section A it drops the two data
indexes, measures the full-scan baseline, recreates the compound index, measures
again, and restores the collection to its exact original index set in a
`finally` block. It never inserts, updates, or deletes documents, and it leaves
PostgreSQL untouched except for read queries. Verified after each run:

```bash
docker compose exec backend python -c "from pymongo import MongoClient; c=MongoClient('mongodb://mongo:27017'); print([n for n in c['disease_wiki']['observations'].index_information()]); print(c['disease_wiki']['observations'].estimated_document_count())"
```

Expected: the three original indexes (`_id_`, `disease_indicator_location_year`,
`who_source_disease_indicator`) and 249,743 documents.

## Connection configuration

The script reads the same environment variables as the application, which are
already set inside the backend container:

- `MONGODB_URI` (e.g. `mongodb://mongo:27017`)
- `MONGODB_DATABASE` (`disease_wiki`), `MONGODB_COLLECTION` (`observations`)
- `DATABASE_URL` (e.g. `postgresql+psycopg2://2003:...@postgres:5432/disease_wiki`)

## Latest saved results

See `reports and rubrics/perf_results.md` for the most recent run.
