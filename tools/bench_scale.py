#!/usr/bin/env python3
"""Scaling benchmark for Disease Wiki (INF2003 Group 73).

Generates N synthetic WHO-style observations into SEPARATE objects, never the
real data, and measures the same query at scale in BOTH databases:

  MongoDB    -> collection  'observations_bench'
  PostgreSQL -> table       'bench.observations'

It mirrors the real schema and cardinalities (46 DOIDs, 99 indicators,
5 location types, 239 locations, 77 years) so index behaviour is realistic.

SAFETY: it only ever creates/drops its own bench collection and bench schema.
The real 'observations' collection and the real public.* tables are untouched.

Usage (inside the backend container):
    python /tmp/bench_scale.py --rows 20000000            # generate + benchmark
    python /tmp/bench_scale.py --rows 20000000 --markdown
    python /tmp/bench_scale.py --cleanup                  # drop bench objects
    python /tmp/bench_scale.py --rows 20000000 --keep     # don't drop at the end
"""

from __future__ import annotations

import argparse
import os
import random
import statistics
import sys
import time

MONGO_BENCH = "observations_bench"
PG_SCHEMA = "bench"
PG_TABLE = "bench.observations"

# Realistic value domains (match real cardinalities).
DOIDS = [f"DOID:{1000 + i}" for i in range(46)]
INDICATORS = [f"IND_{i:04d}" for i in range(99)]
LOCATION_TYPES = ["COUNTRY", "REGION", "GLOBAL", "WORLDBANKINCOMEGROUP", "UNSDGREGION"]
LOCATIONS = [f"L{i:03d}" for i in range(239)]
YEARS = list(range(1949, 2026))  # 77 years


def timed(fn, repeat):
    samples = []
    out = None
    for _ in range(repeat):
        t = time.perf_counter()
        out = fn()
        samples.append((time.perf_counter() - t) * 1000.0)
    return statistics.median(samples), min(samples), out


def rand_row(rng):
    return (
        rng.choice(DOIDS),
        rng.choice(INDICATORS),
        rng.choice(LOCATION_TYPES),
        rng.choice(LOCATIONS),
        rng.choice(YEARS),
        round(rng.uniform(0, 1000), 2),
        "WHO_GHO",
    )


# --------------------------- MongoDB ---------------------------

def mongo_collection():
    from pymongo import MongoClient

    uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
    client = MongoClient(uri, serverSelectionTimeoutMS=3000)
    client.admin.command("ping")
    db = client[os.getenv("MONGODB_DATABASE", "disease_wiki")]
    return client, db


def mongo_generate(db, rows, batch=50000):
    col = db[MONGO_BENCH]
    col.drop()
    rng = random.Random(42)
    done = 0
    while done < rows:
        n = min(batch, rows - done)
        docs = []
        for _ in range(n):
            d, ind, lt, loc, yr, val, sp = rand_row(rng)
            docs.append({
                "doid": d, "indicator_code": ind, "location_type": lt,
                "location": loc, "year": yr, "value": val, "source_provider": sp,
            })
        col.insert_many(docs, ordered=False)
        done += n
        print(f"\r  Mongo inserted {done:,}/{rows:,}", end="", flush=True)
    print()
    return col


# --------------------------- PostgreSQL ---------------------------

def pg_connect():
    url = os.getenv(
        "DATABASE_URL",
        "postgresql+psycopg2://2003:ilove2003@localhost:5432/disease_wiki",
    ).replace("postgresql+psycopg2://", "postgresql://")
    import psycopg2

    conn = psycopg2.connect(url)
    conn.autocommit = True
    return conn


def pg_generate(conn, rows, batch=100000):
    import io

    with conn.cursor() as cur:
        cur.execute(f"CREATE SCHEMA IF NOT EXISTS {PG_SCHEMA};")
        cur.execute(f"DROP TABLE IF EXISTS {PG_TABLE};")
        cur.execute(f"""
            CREATE TABLE {PG_TABLE} (
                id            bigserial PRIMARY KEY,
                doid          varchar(50)  NOT NULL,
                indicator_code varchar(50) NOT NULL,
                location_type varchar(50)  NOT NULL,
                location      varchar(50)  NOT NULL,
                year          int          NOT NULL,
                value         double precision,
                source_provider varchar(20)
            );
        """)
    rng = random.Random(42)
    done = 0
    while done < rows:
        n = min(batch, rows - done)
        buf = io.StringIO()
        for _ in range(n):
            d, ind, lt, loc, yr, val, sp = rand_row(rng)
            buf.write(f"{d}\t{ind}\t{lt}\t{loc}\t{yr}\t{val}\t{sp}\n")
        buf.seek(0)
        with conn.cursor() as cur:
            cur.copy_expert(
                f"COPY {PG_TABLE} (doid,indicator_code,location_type,location,year,"
                f"value,source_provider) FROM STDIN WITH (FORMAT text)",
                buf,
            )
        done += n
        print(f"\r  Postgres inserted {done:,}/{rows:,}", end="", flush=True)
    print()
    with conn.cursor() as cur:
        cur.execute(f"ANALYZE {PG_TABLE};")


# --------------------------- Cleanup ---------------------------

def cleanup():
    client, db = mongo_collection()
    db[MONGO_BENCH].drop()
    client.close()
    conn = pg_connect()
    with conn.cursor() as cur:
        cur.execute(f"DROP SCHEMA IF EXISTS {PG_SCHEMA} CASCADE;")
    conn.close()
    print("Dropped MongoDB 'observations_bench' and PostgreSQL schema 'bench'.")


# --------------------------- Benchmark ---------------------------

def row_out(md, cells):
    print(("| " + " | ".join(str(c) for c in cells) + " |") if md
          else "  ".join(str(c).ljust(26) for c in cells))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--rows", type=int, default=20_000_000)
    ap.add_argument("--repeat", type=int, default=5)
    ap.add_argument("--markdown", action="store_true")
    ap.add_argument("--cleanup", action="store_true", help="drop bench objects and exit")
    ap.add_argument("--keep", action="store_true", help="keep bench objects at the end")
    args = ap.parse_args()
    md = args.markdown

    if args.cleanup:
        cleanup()
        return

    doid = DOIDS[0]
    ind = INDICATORS[0]
    yr = YEARS[-1]

    # ---------- generate ----------
    print(f"Generating {args.rows:,} synthetic rows into SEPARATE bench objects...")
    client, db = mongo_collection()
    t = time.perf_counter()
    col = mongo_generate(db, args.rows)
    print(f"  Mongo load: {time.perf_counter()-t:.1f}s")

    conn = pg_connect()
    t = time.perf_counter()
    pg_generate(conn, args.rows)
    print(f"  Postgres load: {time.perf_counter()-t:.1f}s")

    # ---------- MongoDB: scan vs index ----------
    print("\n==== MongoDB: selective query, no index vs compound index ====")
    sel = [{"$match": {"doid": doid, "indicator_code": ind, "year": yr}},
           {"$group": {"_id": "$location", "v": {"$last": "$value"}}}]
    m_scan_med, _, _ = timed(lambda: list(col.aggregate(sel, allowDiskUse=True)), args.repeat)
    t = time.perf_counter()
    col.create_index([("doid", 1), ("indicator_code", 1), ("location_type", 1),
                      ("location", 1), ("year", 1)], name="bench_idx")
    m_build = (time.perf_counter() - t) * 1000
    m_idx_med, _, _ = timed(lambda: list(col.aggregate(sel, allowDiskUse=True)), args.repeat)

    # ---------- PostgreSQL: seq scan vs index ----------
    print("==== PostgreSQL: selective query, seq scan vs b-tree index ====")

    def pg_sel():
        with conn.cursor() as cur:
            cur.execute(
                f"SELECT location, value FROM {PG_TABLE} "
                f"WHERE doid=%s AND indicator_code=%s AND year=%s",
                (doid, ind, yr),
            )
            return cur.fetchall()

    p_scan_med, _, _ = timed(pg_sel, args.repeat)
    t = time.perf_counter()
    with conn.cursor() as cur:
        cur.execute(
            f"CREATE INDEX bench_idx ON {PG_TABLE} "
            f"(doid, indicator_code, location_type, location, year);"
        )
        cur.execute(f"ANALYZE {PG_TABLE};")
    p_build = (time.perf_counter() - t) * 1000
    p_idx_med, _, _ = timed(pg_sel, args.repeat)

    # ---------- report ----------
    def spd(a, b):
        return f"{a/b:.1f}x" if b else "n/a"

    print("\n" + "=" * 60)
    print(f"RESULTS at {args.rows:,} rows (median of {args.repeat} runs)")
    print("=" * 60)
    row_out(md, ["Engine", "No index (ms)", "With index (ms)", "Speedup", "Build (ms)"])
    if md:
        row_out(md, ["---"] * 5)
    row_out(md, ["MongoDB", f"{m_scan_med:.1f}", f"{m_idx_med:.2f}",
                 spd(m_scan_med, m_idx_med), f"{m_build:.0f}"])
    row_out(md, ["PostgreSQL", f"{p_scan_med:.1f}", f"{p_idx_med:.2f}",
                 spd(p_scan_med, p_idx_med), f"{p_build:.0f}"])
    print("\nNote: synthetic uniform data in separate bench objects. Demonstrates")
    print("index behaviour at scale; not a model of real WHO data distribution.")

    conn.close()
    if not args.keep:
        cleanup()
    else:
        client.close()
        print("\nKept bench objects (--keep). Run with --cleanup to remove them.")


if __name__ == "__main__":
    main()
