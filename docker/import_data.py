"""Import the team's original exports into empty Docker databases, once.

Run with `docker compose run --rm data-import` while the backend is stopped.
Existing populated databases are preserved; source files are mounted read-only.
"""

import json
import os
from pathlib import Path
import re
import sys
from uuid import uuid4

from bson import json_util
import psycopg2
from pymongo import MongoClient
from pymongo.write_concern import WriteConcern
from sqlalchemy.engine import make_url


def adapt_sql(source):
    """Remove only the known dump's database wrapper and original ownership."""
    lines = []
    for line in source.splitlines():
        if re.fullmatch(r"\\(?:un)?restrict [A-Za-z0-9]+", line):
            continue
        if line == r"\connect disease_wiki":
            continue
        if line in (
            "DROP DATABASE disease_wiki;",
            "ALTER DATABASE disease_wiki OWNER TO postgres;",
        ):
            continue
        if re.fullmatch(r"CREATE DATABASE disease_wiki WITH .*;", line):
            continue
        if re.fullmatch(r"ALTER (?:TABLE|SEQUENCE) public\.\w+ OWNER TO postgres;", line):
            continue
        if line.startswith("\\") or re.match(r"(?:DROP|CREATE|ALTER) DATABASE\b", line):
            raise ValueError("Unexpected database/psql command in SQL export")
        lines.append(line)
    sql = "\n".join(lines)
    expected = set(re.findall(r"^CREATE TABLE public\.(\w+) \(", sql, re.MULTILINE))
    if "diseases" not in expected:
        raise ValueError("SQL export does not contain the expected disease schema")
    return sql, expected


def import_postgres(path):
    sql, expected = adapt_sql(path.read_text(encoding="utf-8"))
    url = make_url(os.environ["DATABASE_URL"])
    connection = psycopg2.connect(
        host=url.host, port=url.port or 5432, user=url.username,
        password=url.password, dbname=url.database,
    )
    try:
        with connection:
            with connection.cursor() as cursor:
                # Serialise simultaneous invocations of this setup command.
                cursor.execute("SELECT pg_advisory_xact_lock(2003, 1)")
                cursor.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                existing = {row[0] for row in cursor.fetchall()}
                if existing:
                    if not expected.issubset(existing):
                        raise RuntimeError("PostgreSQL has an incomplete/unrelated schema; refusing to overwrite it")
                    print("PostgreSQL schema already exists; preserving its data.", flush=True)
                else:
                    # psycopg executes the adapted dump inside this transaction.
                    # Objects are owned by the connecting user, not a new postgres role.
                    cursor.execute(sql)
                    print("PostgreSQL schema and data imported in one transaction.", flush=True)
                cursor.execute("SELECT count(*) FROM public.diseases")
                print(f"PostgreSQL diseases: {cursor.fetchone()[0]}", flush=True)
    finally:
        connection.close()


def documents(path, chunk_size=1024 * 1024):
    """Stream an Extended JSON array without loading the 138 MB export at once."""
    decoder = json.JSONDecoder(object_hook=json_util.object_hook)
    with path.open(encoding="utf-8") as stream:
        buffer = ""
        eof = False

        def refill():
            nonlocal buffer, eof
            chunk = stream.read(chunk_size)
            buffer += chunk
            eof = not chunk

        def whitespace():
            nonlocal buffer
            buffer = buffer.lstrip()
            while not buffer and not eof:
                refill()
                buffer = buffer.lstrip()

        whitespace()
        if not buffer.startswith("["):
            raise ValueError("MongoDB export must be a JSON array")
        buffer = buffer[1:]
        whitespace()
        if not buffer.startswith("]"):
            while True:
                while True:
                    try:
                        document, end = decoder.raw_decode(buffer)
                        break
                    except json.JSONDecodeError:
                        if eof:
                            raise
                        refill()
                if not isinstance(document, dict) or "_id" not in document:
                    raise ValueError("Every exported observation must have an _id")
                buffer = buffer[end:]
                yield document
                whitespace()
                if buffer.startswith("]"):
                    break
                if not buffer.startswith(","):
                    raise ValueError("Expected comma between MongoDB documents")
                buffer = buffer[1:]
                whitespace()
        buffer = buffer[1:]
        whitespace()
        if buffer:
            raise ValueError("Unexpected content after MongoDB JSON array")


def observation_indexes(collection):
    collection.create_index(
        [("doid", 1), ("indicator_code", 1), ("location_type", 1),
         ("location", 1), ("year", 1)],
        name="disease_indicator_location_year",
    )
    collection.create_index(
        [("source_provider", 1), ("doid", 1), ("indicator_code", 1)],
        name="who_source_disease_indicator",
    )


def import_mongo(path):
    with MongoClient(os.environ["MONGODB_URI"], serverSelectionTimeoutMS=10000) as client:
        database = client[os.environ.get("MONGODB_DATABASE", "disease_wiki")]
        name = os.environ.get("MONGODB_COLLECTION", "observations")
        concern = WriteConcern(w="majority", j=True)
        target = database.get_collection(name, write_concern=concern)
        if name in database.list_collection_names():
            count = target.count_documents({})
            if not count:
                raise RuntimeError("MongoDB target collection already exists but is empty; inspect it before importing")
            observation_indexes(target)
            print(f"MongoDB already has {count} observations; preserving its data.", flush=True)
            return

        staging = database.get_collection("_import_" + uuid4().hex, write_concern=concern)
        count = 0
        try:
            batch = []
            for document in documents(path):
                batch.append(document)
                if len(batch) == 1000:
                    staging.insert_many(batch)
                    count += len(batch)
                    batch.clear()
                    if count % 50000 == 0:
                        print(f"MongoDB staged {count} observations...", flush=True)
            if batch:
                staging.insert_many(batch)
                count += len(batch)
            if not count or staging.count_documents({}) != count:
                raise RuntimeError("MongoDB imported document count did not match the export")
            observation_indexes(staging)
            # Publish only a complete import; never replace an existing collection.
            staging.rename(name, dropTarget=False)
            print(f"MongoDB imported {count} observations with indexes.", flush=True)
        finally:
            # This unique staging name is absent after a successful rename.
            staging.drop()


def main():
    sql_path = Path("/imports/sql/disease_wiki.sql")
    mongo_path = Path("/imports/nosql/disease_wiki.observations.json")
    for path in (sql_path, mongo_path):
        if not path.is_file():
            raise FileNotFoundError(f"Required export missing: {path}")
    import_postgres(sql_path)
    sys.path.insert(0, "/app/backend")
    import setup_db

    skipped = setup_db.setup_postgres()
    import_mongo(mongo_path)
    skipped += setup_db.setup_mongo()
    for reason in skipped:
        print("Skipped:", reason, flush=True)
    print("Import setup complete. You can start the backend.", flush=True)


if __name__ == "__main__":
    main()
