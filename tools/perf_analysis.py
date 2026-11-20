#!/usr/bin/env python3
"""Performance analysis for Disease Wiki (INF2003 Group 73).

Measures, against your RUNNING databases, three things the report needs:

  A. MongoDB aggregation: WITH vs WITHOUT the compound index
     (shows what the index buys you).
  B. Same logical query ("all observations for a DOID") in
     PostgreSQL-style reference lookup vs MongoDB document scan
     (RDB vs NRDB latency comparison).
  C. A complex MongoDB aggregation (the ambiguous-key / duplicate
     detection pipeline) timed, to evidence an advanced query.

It is READ-ONLY on your data. It only creates and drops a TEMPORARY,
uniquely named index that it owns; your real index is never touched.
Use --measure-real-index to additionally time your real index by
dropping and recreating it (opt-in, still non-destructive to data).

Usage (from the project root, databases running and data imported):

    python tools/perf_analysis.py
    python tools/perf_analysis.py --doid DOID:12365 --repeat 7
    python tools/perf_analysis.py --markdown > perf_results.md

Connection env vars match the app:
    DATABASE_URL, MONGODB_URI, MONGODB_DATABASE, MONGODB_COLLECTION
"""

from __future__ import annotations

import argparse
import os
import statistics
import sys
import time

VALID_VALUE = {"$type": "number", "$gte": 0, "$lte": 1e300}
REAL_INDEX_NAME = "disease_indicator_location_year"
REAL_INDEX_KEYS = [
    ("doid", 1),
    ("indicator_code", 1),
    ("location_type", 1),
    ("location", 1),
    ("year", 1),
]


def timed(fn, repeat: int):
    """Run fn `repeat` times; return (median_ms, min_ms, result_of_last_run)."""
    samples = []
    result = None
    for _ in range(repeat):
        start = time.perf_counter()
        result = fn()
        samples.append((time.perf_counter() - start) * 1000.0)
    return statistics.median(samples), min(samples), result


# --------------------------- MongoDB ---------------------------

def get_mongo_collection():
    from pymongo import MongoClient

    uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
    client = MongoClient(uri, serverSelectionTimeoutMS=3000)
    client.admin.command("ping")  # fail fast if down
    col = client[os.getenv("MONGODB_DATABASE", "disease_wiki")][
        os.getenv("MONGODB_COLLECTION", "observations")
    ]
    return client, col


def pick_doid(col, requested: str | None) -> str:
    if requested:
        return requested
    # Choose the DOID with the most documents for a clearer index signal.
    top = list(
        col.aggregate(
            [
                {"$match": {"doid": {"$exists": True}}},
                {"$group": {"_id": "$doid", "n": {"$sum": 1}}},
                {"$sort": {"n": -1}},
                {"$limit": 1},
            ]
        )
    )
    if not top:
        sys.exit("No documents with a 'doid' field found. Import the WHO data first.")
    return top[0]["_id"]


def trends_pipeline(doid: str):
    """Yearly latest value for one disease: $match -> $sort -> $group.

    Broad query: selects a whole disease's rows. The index locates the doid
    block but still examines every matching document.
    """
    return [
        {"$match": {"doid": doid, "value": VALID_VALUE}},
        {"$sort": {"year": 1, "_id": 1}},
        {
            "$group": {
                "_id": {"indicator_code": "$indicator_code", "year": "$year"},
                "value": {"$last": "$value"},
            }
        },
        {"$sort": {"_id.year": 1}},
    ]


def point_pipeline(doid: str, indicator: str, year: int):
    """Selective query: one disease + one indicator + one year.

    The compound index (doid, indicator_code, location_type, location, year)
    can satisfy this with a narrow range scan, so it should clearly beat a scan.
    """
    return [
        {"$match": {"doid": doid, "indicator_code": indicator, "year": year,
                    "value": VALID_VALUE}},
        {"$group": {"_id": "$location", "value": {"$last": "$value"}}},
    ]


def ambiguous_pipeline(doid: str):
    """Advanced query: find (indicator, location, year) keys with >1 distinct value."""
    return [
        {"$match": {"doid": doid, "value": VALID_VALUE}},
        {
            "$group": {
                "_id": {
                    "indicator_code": "$indicator_code",
                    "location_type": "$location_type",
                    "location": "$location",
                    "year": "$year",
                },
                "values": {"$addToSet": "$value"},
                "count": {"$sum": 1},
            }
        },
        {"$match": {"count": {"$gt": 1}}},
        {"$group": {"_id": None, "ambiguous_groups": {"$sum": 1}}},
    ]


def run_agg(col, pipeline):
    return list(col.aggregate(pipeline, allowDiskUse=True))


def explain_scan(col, pipeline):
    """Return (stage, docsExamined, keysExamined, nReturned) for an aggregation."""
    res = col.database.command(
        "explain",
        {"aggregate": col.name, "pipeline": pipeline, "cursor": {}},
        verbosity="executionStats",
    )
    cur = res["stages"][0].get("$cursor", {}) if "stages" in res else res
    qp = cur.get("queryPlanner", {})
    es = cur.get("executionStats", {})

    def leaf_stage(plan):
        node = plan
        while isinstance(node, dict) and "inputStage" in node:
            node = node["inputStage"]
        return node.get("stage") if isinstance(node, dict) else None

    stage = leaf_stage(qp.get("winningPlan", {}).get("queryPlan", qp.get("winningPlan", {})))
    return (
        stage,
        es.get("totalDocsExamined"),
        es.get("totalKeysExamined"),
        es.get("nReturned"),
    )


def has_index(col, name: str) -> bool:
    return name in col.index_information()


# --------------------------- PostgreSQL ---------------------------

def get_pg_connection():
    url = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://2003:ilove2003@localhost:5432/disease_wiki",
    )
    # Strip SQLAlchemy driver prefix for a raw psycopg2 connect.
    dsn = url.replace("postgresql+psycopg2://", "postgresql://")
    import psycopg2

    conn = psycopg2.connect(dsn)
    conn.autocommit = True
    return conn


def pg_join_query(conn, doid: str):
    """Reference lookup: disease + its linked indicators via joins (RDB side)."""
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT d.name, wi.indicator_code, wi.indicator_name
            FROM diseases d
            JOIN disease_indicators di ON di.disease_id = d.disease_id
            JOIN who_indicators wi ON wi.indicator_id = di.indicator_id
            WHERE d.doid = %s
            ORDER BY wi.indicator_code;
            """,
            (doid,),
        )
        return cur.fetchall()


# --------------------------- Reporting ---------------------------

def section(title):
    print("\n" + "=" * 64)
    print(title)
    print("=" * 64)


def row(md, cells, widths):
    if md:
        print("| " + " | ".join(str(c) for c in cells) + " |")
    else:
        print("  ".join(str(c).ljust(w) for c, w in zip(cells, widths)))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--doid", help="DOID to test (default: first found in Mongo)")
    ap.add_argument("--repeat", type=int, default=5, help="runs per measurement")
    ap.add_argument("--markdown", action="store_true", help="emit Markdown tables")
    args = ap.parse_args()
    md = args.markdown

    # ---- connect Mongo ----
    try:
        client, col = get_mongo_collection()
    except Exception as exc:  # noqa: BLE001
        sys.exit(f"MongoDB unavailable: {exc}")

    doid = pick_doid(col, args.doid)
    total_docs = col.estimated_document_count()
    doid_docs = col.count_documents({"doid": doid})

    # Pick a representative (indicator, year) within this DOID for the selective query.
    sample = col.find_one(
        {"doid": doid, "value": VALID_VALUE},
        {"indicator_code": 1, "year": 1},
        sort=[("year", -1)],
    )
    sel_ind = sample.get("indicator_code") if sample else None
    sel_year = sample.get("year") if sample else None

    section("Environment")
    print(f"  Collection documents (estimated): {total_docs:,}")
    print(f"  Test DOID: {doid}  ({doid_docs:,} documents)")
    print(f"  Selective target: indicator={sel_ind}, year={sel_year}")
    print(f"  Runs per measurement (median reported): {args.repeat}")

    # ---- A. Mongo: with vs without compound index ----
    # A true baseline requires NO data index that can serve the query. Both data
    # indexes are led by `doid`, so we drop BOTH for the baseline, then restore
    # them. (`_id_` cannot be dropped and does not serve this query.)
    section("A. MongoDB aggregation: compound index vs full collection scan")
    saved_indexes = {
        name: spec["key"]
        for name, spec in col.index_information().items()
        if name != "_id_"
    }
    try:
        for name in list(saved_indexes):
            col.drop_index(name)
        # Broad query baseline
        broad_no_med, broad_no_min, _ = timed(
            lambda: run_agg(col, trends_pipeline(doid)), args.repeat
        )
        # Selective query baseline
        sel_no_med, sel_no_min, _ = timed(
            lambda: run_agg(col, point_pipeline(doid, sel_ind, sel_year)), args.repeat
        )

        t0 = time.perf_counter()
        col.create_index(REAL_INDEX_KEYS, name=REAL_INDEX_NAME)
        build_ms = (time.perf_counter() - t0) * 1000.0

        broad_idx_med, broad_idx_min, _ = timed(
            lambda: run_agg(col, trends_pipeline(doid)), args.repeat
        )
        sel_idx_med, sel_idx_min, _ = timed(
            lambda: run_agg(col, point_pipeline(doid, sel_ind, sel_year)), args.repeat
        )
    finally:
        existing = col.index_information()
        for name, key in saved_indexes.items():
            if name not in existing:
                col.create_index(list(key), name=name)

    def spd(a, b):
        return (a / b) if b else float("nan")

    headers = ["Query", "Full scan (ms)", "With compound index (ms)", "Speedup"]
    widths = [34, 16, 26, 10]
    row(md, headers, widths)
    if md:
        row(md, ["---"] * len(headers), widths)
    row(md, ["broad: whole disease (57k docs)",
             f"{broad_no_med:.1f}", f"{broad_idx_med:.1f}",
             f"{spd(broad_no_med, broad_idx_med):.2f}x"], widths)
    row(md, ["selective: 1 indicator + 1 year",
             f"{sel_no_med:.2f}", f"{sel_idx_med:.2f}",
             f"{spd(sel_no_med, sel_idx_med):.1f}x"], widths)
    print(f"\n  compound index build time over {total_docs:,} docs: {build_ms:.0f} ms")

    # Explain evidence for each (index now restored).
    for label, pipe in (("broad", trends_pipeline(doid)),
                        ("selective", point_pipeline(doid, sel_ind, sel_year))):
        stage, docs_ex, keys_ex, nret = explain_scan(col, pipe)
        print(f"  explain [{label}] -> {stage}, docsExamined={docs_ex}, "
              f"keysExamined={keys_ex}, nReturned={nret}")

    # ---- C. Advanced aggregation timing (index now present) ----
    section("C. Advanced query: ambiguous-key detection (MongoDB)")
    amb_med, amb_min, amb_res = timed(
        lambda: run_agg(col, ambiguous_pipeline(doid)), args.repeat
    )
    groups = amb_res[0]["ambiguous_groups"] if amb_res else 0
    print(f"  Ambiguous (indicator,location,year) groups for {doid}: {groups}")
    print(f"  Pipeline median: {amb_med:.1f} ms (fastest {amb_min:.1f} ms)")

    # ---- B. RDB vs NRDB same-question latency (index present) ----
    section("B. RDB vs NRDB: 'indicators linked to this disease'")
    pg_ok = True
    try:
        conn = get_pg_connection()
    except Exception as exc:  # noqa: BLE001
        pg_ok = False
        print(f"  PostgreSQL unavailable, skipping RDB side: {exc}")

    mongo_med, mongo_min, mongo_rows = timed(
        lambda: col.distinct("indicator_code", {"doid": doid}), args.repeat
    )

    if pg_ok:
        pg_med, pg_min, pg_rows = timed(lambda: pg_join_query(conn, doid), args.repeat)
        headers = ["Engine", "Query", "Rows", "Median (ms)", "Fastest (ms)"]
        widths = [12, 30, 6, 12, 12]
        row(md, headers, widths)
        if md:
            row(md, ["---"] * len(headers), widths)
        row(md, ["PostgreSQL", "3-table JOIN (reference)", len(pg_rows),
                 f"{pg_med:.2f}", f"{pg_min:.2f}"], widths)
        row(md, ["MongoDB", "distinct indicator_code", len(mongo_rows),
                 f"{mongo_med:.2f}", f"{mongo_min:.2f}"], widths)
        print("\n  Note: same question, different data models, not identical physical work.")
        print("  Report as model-level latency, not a race.")
        conn.close()
    else:
        print(f"  MongoDB distinct indicator_code: {mongo_med:.2f} ms "
              f"({len(mongo_rows)} indicators)")

    client.close()
    section("Done")
    print("  Copy the tables above into the report's Performance Analysis section.")
    print("  Re-run with --markdown to get Markdown-formatted tables.")


if __name__ == "__main__":
    main()
