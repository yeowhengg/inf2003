#!/usr/bin/env python3
"""Production-faithful workflow benchmark for Disease Wiki (INF2003 Group 73).

Mimics the real website read path for a disease's statistics:

  Phase 1 (PostgreSQL): look up the disease and JOIN to its linked WHO
           indicators (diseases -> disease_indicators -> who_indicators),
           returning the disease's DOID and indicator list.
  Phase 2 (MongoDB):    query the observations collection by that DOID
           (optionally narrowed by indicator / year), as get_statistics does.

It measures each phase WITH and WITHOUT the relevant index, so you can show how
indexes speed up both the relational JOIN and the document lookup at scale.

SYNTHETIC + SEPARATE: builds its own objects and never touches real data.
  PostgreSQL schema 'bench':  diseases, disease_indicators, who_indicators, observations
  MongoDB collection:         observations_bench
The real public.* tables and the real 'observations' collection are untouched.

Reuses the 20M 'bench.observations' / 'observations_bench' if already present.

Usage (inside the backend container):
    python /tmp/bench_workflow.py                 # build ref tables, benchmark
    python /tmp/bench_workflow.py --markdown
    python /tmp/bench_workflow.py --cleanup       # drop everything bench-related
"""

from __future__ import annotations

import argparse
import os
import random
import statistics
import time

PG_SCHEMA = "bench"
MONGO_BENCH = "observations_bench"

# Must match the domains used by bench_scale.py so joins find matches.
DOIDS = [f"DOID:{1000 + i}" for i in range(46)]
INDICATORS = [f"IND_{i:04d}" for i in range(99)]


def timed(fn, repeat):
    s = []
    out = None
    for _ in range(repeat):
        t = time.perf_counter()
        out = fn()
        s.append((time.perf_counter() - t) * 1000.0)
    return statistics.median(s), min(s), out


# --------------------------- PostgreSQL ---------------------------

def pg_connect():
    url = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://2003:ilove2003@localhost:5432/disease_wiki",
    ).replace("postgresql+psycopg2://", "postgresql://")
    import psycopg2

    c = psycopg2.connect(url)
    c.autocommit = True
    return c


def pg_build_reference(conn):
    """Create the relational reference tables the real app joins across."""
    with conn.cursor() as cur:
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {PG_SCHEMA};")
        cur.execute(f"DROP TABLE IF EXISTS {PG_SCHEMA}.disease_indicators;")
        cur.execute(f"DROP TABLE IF EXISTS {PG_SCHEMA}.who_indicators;")
        cur.execute(f"DROP TABLE IF EXISTS {PG_SCHEMA}.diseases;")
        cur.execute(f"""
            CREATE TABLE {PG_SCHEMA}.diseases (
                disease_id serial PRIMARY KEY,
                doid varchar(50) NOT NULL UNIQUE,
                name varchar(255) NOT NULL
            );
            CREATE TABLE {PG_SCHEMA}.who_indicators (
                indicator_id serial PRIMARY KEY,
                indicator_code varchar(50) NOT NULL UNIQUE,
                indicator_name text NOT NULL
            );
            CREATE TABLE {PG_SCHEMA}.disease_indicators (
                disease_id int NOT NULL,
                indicator_id int NOT NULL,
                PRIMARY KEY (disease_id, indicator_id)
            );
        """)
        # Diseases
        for i, d in enumerate(DOIDS):
            cur.execute(
                f"INSERT INTO {PG_SCHEMA}.diseases (doid, name) VALUES (%s, %s)",
                (d, f"Synthetic disease {i}"),
            )
        # Indicators
        for i, code in enumerate(INDICATORS):
            cur.execute(
                f"INSERT INTO {PG_SCHEMA}.who_indicators (indicator_code, indicator_name)"
                f" VALUES (%s, %s)",
                (code, f"Indicator {code} full name"),
            )
        # Links: give each disease ~10 indicators (mirrors the real many-to-many)
        rng = random.Random(7)
        cur.execute(f"SELECT disease_id, doid FROM {PG_SCHEMA}.diseases;")
        dids = cur.fetchall()
        cur.execute(f"SELECT indicator_id FROM {PG_SCHEMA}.who_indicators;")
        iids = [r[0] for r in cur.fetchall()]
        for did, _ in dids:
            for iid in rng.sample(iids, 10):
                cur.execute(
                    f"INSERT INTO {PG_SCHEMA}.disease_indicators (disease_id, indicator_id)"
                    f" VALUES (%s,%s) ON CONFLICT DO NOTHING",
                    (did, iid),
                )
        cur.execute(f"ANALYZE {PG_SCHEMA}.diseases;")
        cur.execute(f"ANALYZE {PG_SCHEMA}.who_indicators;")
        cur.execute(f"ANALYZE {PG_SCHEMA}.disease_indicators;")


def pg_phase1_join(conn, doid):
    """Phase 1: disease lookup + JOIN to its indicators (returns indicator names)."""
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT d.doid, wi.indicator_code, wi.indicator_name
            FROM {PG_SCHEMA}.diseases d
            JOIN {PG_SCHEMA}.disease_indicators di ON di.disease_id = d.disease_id
            JOIN {PG_SCHEMA}.who_indicators wi ON wi.indicator_id = di.indicator_id
            WHERE d.doid = %s
            ORDER BY wi.indicator_code;
        """, (doid,))
        return cur.fetchall()


# --------------------------- MongoDB ---------------------------

def mongo_db():
    from pymongo import MongoClient

    uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
    client = MongoClient(uri, serverSelectionTimeoutMS=3000)
    client.admin.command("ping")
    return client, client[os.getenv("MONGODB_DATABASE", "disease_wiki")]


def mongo_phase2(col, doid, indicator):
    """Phase 2: the get_statistics-style lookup by DOID (+ indicator)."""
    pipe = [
        {"$match": {"doid": doid, "indicator_code": indicator}},
        {"$group": {"_id": {"loc": "$location", "year": "$year"},
                    "value": {"$last": "$value"}}},
    ]
    return list(col.aggregate(pipe, allowDiskUse=True))


# --------------------------- cleanup ---------------------------

def cleanup():
    conn = pg_connect()
    with conn.cursor() as cur:
        cur.execute(f"DROP SCHEMA IF EXISTS {PG_SCHEMA} CASCADE;")
    conn.close()
    client, db = mongo_db()
    db[MONGO_BENCH].drop()
    client.close()
    print("Dropped PostgreSQL schema 'bench' and MongoDB 'observations_bench'.")


# --------------------------- main ---------------------------

def row_out(md, cells):
    print(("| " + " | ".join(str(c) for c in cells) + " |") if md
          else "  ".join(str(c).ljust(30) for c in cells))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--markdown", action="store_true")
    ap.add_argument("--cleanup", action="store_true")
    args = ap.parse_args()
    md = args.markdown

    if args.cleanup:
        cleanup()
        return

    doid = DOIDS[0]
    conn = pg_connect()
    client, db = mongo_db()
    col = db[MONGO_BENCH]

    if col.estimated_document_count() == 0:
        print("ERROR: observations_bench is empty. Run bench_scale.py first "
              "to generate the 20M observation rows.")
        return

    # pick an indicator this disease actually links to (built below)
    print("Building relational reference tables (diseases, indicators, links)...")
    pg_build_reference(conn)
    links = pg_phase1_join(conn, doid)  # has the index-free table right now
    indicator = links[0][1] if links else INDICATORS[0]
    print(f"  Test disease {doid} links to {len(links)} indicators; "
          f"using indicator {indicator} for phase 2.")

    # ---------- PHASE 1: PostgreSQL JOIN, no index vs index on join keys ----------
    print("\n==== PHASE 1 (PostgreSQL): disease -> indicators JOIN ====")
    # Baseline: drop the FK-side indexes that help the join (keep PKs only).
    with conn.cursor() as cur:
        cur.execute(f"DROP INDEX IF EXISTS {PG_SCHEMA}.ix_di_disease;")
        cur.execute(f"DROP INDEX IF EXISTS {PG_SCHEMA}.ix_di_indicator;")
        cur.execute(f"ANALYZE {PG_SCHEMA}.disease_indicators;")
    p1_scan_med, _, _ = timed(lambda: pg_phase1_join(conn, doid), args.repeat)

    with conn.cursor() as cur:
        cur.execute(f"CREATE INDEX ix_di_disease ON {PG_SCHEMA}.disease_indicators(disease_id);")
        cur.execute(f"CREATE INDEX ix_di_indicator ON {PG_SCHEMA}.disease_indicators(indicator_id);")
        cur.execute(f"ANALYZE {PG_SCHEMA}.disease_indicators;")
    p1_idx_med, _, _ = timed(lambda: pg_phase1_join(conn, doid), args.repeat)

    # ---------- PHASE 2: MongoDB lookup by DOID, no index vs compound index ----------
    print("==== PHASE 2 (MongoDB): observations lookup by DOID ====")
    saved = {n: s["key"] for n, s in col.index_information().items() if n != "_id_"}
    try:
        for n in list(saved):
            col.drop_index(n)
        p2_scan_med, _, _ = timed(lambda: mongo_phase2(col, doid, indicator), args.repeat)
        col.create_index([("doid", 1), ("indicator_code", 1), ("location_type", 1),
                          ("location", 1), ("year", 1)], name="bench_idx")
        p2_idx_med, _, _ = timed(lambda: mongo_phase2(col, doid, indicator), args.repeat)
    finally:
        existing = col.index_information()
        for n, k in saved.items():
            if n not in existing:
                col.create_index(list(k), name=n)

    # ---------- end-to-end (production path): phase1 + phase2 ----------
    def e2e():
        d = pg_phase1_join(conn, doid)
        return mongo_phase2(col, d[0][0] if d else doid, indicator)

    e2e_med, _, _ = timed(e2e, args.repeat)

    def spd(a, b):
        return f"{a/b:.1f}x" if b else "n/a"

    print("\n" + "=" * 64)
    print(f"PRODUCTION-FAITHFUL WORKFLOW (median of {args.repeat} runs)")
    print("=" * 64)
    row_out(md, ["Phase", "No index (ms)", "With index (ms)", "Speedup"])
    if md:
        row_out(md, ["---"] * 4)
    row_out(md, ["1. PostgreSQL JOIN (disease->indicators)",
                 f"{p1_scan_med:.3f}", f"{p1_idx_med:.3f}", spd(p1_scan_med, p1_idx_med)])
    row_out(md, ["2. MongoDB lookup by DOID (20M docs)",
                 f"{p2_scan_med:.1f}", f"{p2_idx_med:.2f}", spd(p2_scan_med, p2_idx_med)])
    print(f"\n  End-to-end (both phases, all indexes present): {e2e_med:.2f} ms")
    print("  This is the real website read path: Postgres join -> DOID -> Mongo query.")
    print("\n  Note: synthetic data in separate bench objects; mimics the production")
    print("  read workflow but with uniform data and a single client.")

    conn.close()
    client.close()


if __name__ == "__main__":
    main()
