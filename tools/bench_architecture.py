#!/usr/bin/env python3
"""Architecture comparison benchmark for Disease Wiki (INF2003 Group 73).

Compares TWO ways of answering the SAME question, each with and without indexes:

  The question: "For disease <DOID>, return its statistics (indicator name +
                 location + year + value) for one indicator."

  Architecture A (all-relational):
     reference tables JOIN the PostgreSQL observations table (20M rows),
     joining observations -> who_indicators to attach the indicator name.

  Architecture B (the real Disease Wiki design):
     PostgreSQL reference lookup gives the DOID, then MongoDB returns the
     observations for that DOID from a 20M-document collection (indicator
     name embedded in each document, no cross-store join).

For each architecture it measures latency WITHOUT the observation index
(full scan) and WITH the compound index, so you can compare both the designs
and the effect of indexing on each.

SYNTHETIC + SEPARATE: uses only the 'bench' schema and 'observations_bench'
collection. Real public.* tables and the real 'observations' collection are
never touched. Both observation stores already hold the same 20M rows.

Usage (inside the backend container):
    python /tmp/bench_architecture.py --repeat 5 --markdown
"""

from __future__ import annotations

import argparse
import os
import statistics
import time

PG_SCHEMA = "bench"
MONGO_BENCH = "observations_bench"
IDX_KEYS = [("doid", 1), ("indicator_code", 1), ("location_type", 1),
            ("location", 1), ("year", 1)]
PG_IDX_COLS = "(doid, indicator_code, location_type, location, year)"


def timed(fn, repeat):
    s = []
    out = None
    for _ in range(repeat):
        t = time.perf_counter()
        out = fn()
        s.append((time.perf_counter() - t) * 1000.0)
    return statistics.median(s), min(s), out


# --------------------------- connections ---------------------------

def pg_connect():
    url = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://2003:ilove2003@localhost:5432/disease_wiki",
    ).replace("postgresql+psycopg2://", "postgresql://")
    import psycopg2

    c = psycopg2.connect(url)
    c.autocommit = True
    return c


def mongo_db():
    from pymongo import MongoClient

    uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
    client = MongoClient(uri, serverSelectionTimeoutMS=3000)
    client.admin.command("ping")
    return client, client[os.getenv("MONGODB_DATABASE", "disease_wiki")]


# --------------------------- Architecture A (all relational) ---------------------------

def arch_a_query(conn, doid, indicator):
    """Reference JOIN observations, attaching the indicator name from who_indicators."""
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT o.doid, wi.indicator_name, o.location, o.year, o.value
            FROM {PG_SCHEMA}.observations o
            JOIN {PG_SCHEMA}.who_indicators wi
              ON wi.indicator_code = o.indicator_code
            WHERE o.doid = %s AND o.indicator_code = %s
            ORDER BY o.year DESC
            LIMIT 50;
        """, (doid, indicator))
        return cur.fetchall()


# --------------------------- Architecture B (real design) ---------------------------

def arch_b_query(conn, col, disease_id_doid, indicator):
    """Postgres reference lookup for the DOID, then Mongo observation query."""
    # Phase 1: reference lookup (tiny) to obtain the DOID, as the real app does.
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT doid FROM {PG_SCHEMA}.diseases WHERE doid = %s", (disease_id_doid,)
        )
        got = cur.fetchone()
    doid = got[0] if got else disease_id_doid
    # Phase 2: Mongo returns observations for that DOID (indicator name embedded).
    pipe = [
        {"$match": {"doid": doid, "indicator_code": indicator}},
        {"$sort": {"year": -1}},
        {"$limit": 50},
        {"$project": {"_id": 0, "doid": 1, "indicator_code": 1,
                      "location": 1, "year": 1, "value": 1}},
    ]
    return list(col.aggregate(pipe, allowDiskUse=True))


# --------------------------- index control ---------------------------

def pg_drop_obs_index(conn):
    with conn.cursor() as cur:
        cur.execute(f"DROP INDEX IF EXISTS {PG_SCHEMA}.bench_idx;")
        cur.execute(f"ANALYZE {PG_SCHEMA}.observations;")


def pg_create_obs_index(conn):
    with conn.cursor() as cur:
        cur.execute(
            f"CREATE INDEX IF NOT EXISTS bench_idx "
            f"ON {PG_SCHEMA}.observations {PG_IDX_COLS};"
        )
        cur.execute(f"ANALYZE {PG_SCHEMA}.observations;")


def mongo_drop_index(col):
    if "bench_idx" in col.index_information():
        col.drop_index("bench_idx")


def mongo_create_index(col):
    if "bench_idx" not in col.index_information():
        col.create_index(IDX_KEYS, name="bench_idx")


# --------------------------- main ---------------------------

def row_out(md, cells):
    print(("| " + " | ".join(str(c) for c in cells) + " |") if md
          else "  ".join(str(c).ljust(32) for c in cells))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--doid", default="DOID:1000")
    ap.add_argument("--indicator", default="IND_0000")
    ap.add_argument("--markdown", action="store_true")
    args = ap.parse_args()
    md = args.markdown
    doid, indicator = args.doid, args.indicator

    conn = pg_connect()
    client, db = mongo_db()
    col = db[MONGO_BENCH]

    if col.estimated_document_count() == 0:
        print("ERROR: observations_bench empty. Run bench_scale.py first.")
        return

    # Record original index state so we restore it exactly.
    pg_had = False
    with conn.cursor() as cur:
        cur.execute("SELECT 1 FROM pg_indexes WHERE schemaname=%s AND indexname='bench_idx'",
                    (PG_SCHEMA,))
        pg_had = cur.fetchone() is not None
    mongo_had = "bench_idx" in col.index_information()

    print(f"Question: statistics for {doid}, indicator {indicator} (top 50 by year)")
    print(f"Observation rows: Postgres & Mongo each hold 20,000,000 synthetic rows.\n")

    try:
        # ---------- NO INDEX on the observation store ----------
        pg_drop_obs_index(conn)
        mongo_drop_index(col)
        a_scan_med, _, a_rows = timed(lambda: arch_a_query(conn, doid, indicator), args.repeat)
        b_scan_med, _, b_rows = timed(
            lambda: arch_b_query(conn, col, doid, indicator), args.repeat)

        # ---------- WITH INDEX on the observation store ----------
        pg_create_obs_index(conn)
        mongo_create_index(col)
        a_idx_med, _, _ = timed(lambda: arch_a_query(conn, doid, indicator), args.repeat)
        b_idx_med, _, _ = timed(
            lambda: arch_b_query(conn, col, doid, indicator), args.repeat)
    finally:
        # Restore original index state.
        if pg_had:
            pg_create_obs_index(conn)
        else:
            pg_drop_obs_index(conn)
        if mongo_had:
            mongo_create_index(col)
        else:
            mongo_drop_index(col)

    def spd(a, b):
        return f"{a/b:.1f}x" if b else "n/a"

    print("=" * 70)
    print(f"ARCHITECTURE COMPARISON (median of {args.repeat} runs)")
    print("=" * 70)
    row_out(md, ["Architecture", "No index (ms)", "With index (ms)", "Index speedup"])
    if md:
        row_out(md, ["---"] * 4)
    row_out(md, ["A. Reference JOIN Postgres observations",
                 f"{a_scan_med:.1f}", f"{a_idx_med:.2f}", spd(a_scan_med, a_idx_med)])
    row_out(md, ["B. Reference -> DOID -> Mongo observations",
                 f"{b_scan_med:.1f}", f"{b_idx_med:.2f}", spd(b_scan_med, b_idx_med)])
    print(f"\n  Rows returned: A={len(a_rows)}, B={len(b_rows)} (should match).")
    print("\n  A = all-relational (observations as a Postgres table, joined to indicators).")
    print("  B = the real Disease Wiki design (observations in MongoDB, name embedded).")
    print("  Synthetic uniform data, single client, warm cache. Same 20M rows both sides.")

    conn.close()
    client.close()


if __name__ == "__main__":
    main()
