# WHO statistics ETL

The disease page's **Download and import WHO statistics** button uses:

- `download_who.download_observations(mapping)` downloads all pages of each selected WHO indicator and retains source IDs, dimensions and provenance.
- `prepare_mdb.join_observations(...)` joins downloaded WHO rows to reviewed disease mappings.
- `import_mdb.import_observations(frame, collection)` upserts downloaded measurements using stable WHO IDs, without clearing the collection. Revised values update existing source records.

The website uses existing SQL mappings, reviewed `final_mappings.csv` associations, or an official indicator explicitly selected by the user. It never guesses a disease association from a search result. WHO download failures produce an error without falling back to the old snapshot.

From the project root:

```bash
python ETL/prepare_mdb.py --doid DOID:1612
python ETL/import_mdb.py
```

The commands above retain the offline workflow: read `data/who_statistics.csv` and `data/final_mappings.csv`, then prepare and import `data/mongodb_observations.csv`.

For a **live WHO download and MongoDB import**, using reviewed CSV mappings:

```bash
python ETL/download_who.py --doid DOID:1612
```

Add `--download-only` to save a validated `data/who_live_observations.csv` without importing it, or `--output PATH` for a different destination. Omit `--doid` for all reviewed mappings. Website-only links saved in SQL are used by the website; this command uses the CSV. MongoDB connection variables are `MONGODB_URI`, `MONGODB_DATABASE` and `MONGODB_COLLECTION`, with the same local defaults as the website. Install `backend/requirements.txt` for this workflow.

Downloads use the WHO-documented GHO API at https://ghoapi.azureedge.net/api/. WHO has announced its migration: https://www.who.int/data/gho/legacy. Unsupported response schemas fail explicitly. Pagination, source IDs, retries and error behaviour are covered by offline fixtures; a live run still requires internet and local database access.

Importing these Python modules does not run a pipeline or connect to a database. The other scripts in this folder retain their original standalone workflows.
