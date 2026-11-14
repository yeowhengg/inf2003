"""Check real replication using uniquely named, temporary test objects.

docker compose run --rm --no-deps data-import python /setup/verify_replication.py
"""

from contextlib import closing
import os
import time
from uuid import uuid4

import psycopg2
from psycopg2 import errors, sql
from pymongo import MongoClient, ReadPreference
from pymongo.errors import NotPrimaryError, OperationFailure
from pymongo.write_concern import WriteConcern
from sqlalchemy.engine import make_url


def wait_for(label, check):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.25)
    raise AssertionError(f"Timed out: {label}")


def postgres_connection(variable):
    url = make_url(os.environ[variable])
    connection = psycopg2.connect(
        host=url.host, port=url.port or 5432, user=url.username,
        password=url.password, dbname=url.database, connect_timeout=10,
    )
    connection.autocommit = True
    return connection


def scalar(connection, statement, parameters=None):
    with connection.cursor() as cursor:
        cursor.execute(statement, parameters)
        return cursor.fetchone()[0] if cursor.description else None


def verify_postgres():
    with closing(postgres_connection("DATABASE_URL")) as primary, closing(
        postgres_connection("DATABASE_READ_URL")
    ) as replica:
        assert not scalar(primary, "SELECT pg_is_in_recovery()")
        assert scalar(replica, "SELECT pg_is_in_recovery()")
        assert scalar(primary, "SELECT rolreplication AND NOT rolsuper FROM pg_roles WHERE rolname='replicator'")
        assert scalar(primary, "SELECT count(*) FROM pg_stat_replication WHERE application_name='postgres-replica' AND state='streaming'") == 1

        schema = "replication_check_" + uuid4().hex
        table = sql.Identifier(schema, "probe")
        scalar(primary, sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            scalar(primary, sql.SQL("CREATE TABLE {} (id integer PRIMARY KEY)").format(table))
            scalar(primary, sql.SQL("INSERT INTO {} VALUES (1)").format(table))

            def copied():
                try:
                    return scalar(replica, sql.SQL("SELECT count(*) FROM {}").format(table)) == 1
                except (errors.UndefinedTable, errors.InvalidSchemaName):
                    return False

            wait_for("PostgreSQL insert to replicate", copied)
            try:
                scalar(replica, sql.SQL("INSERT INTO {} VALUES (2)").format(table))
            except errors.ReadOnlySqlTransaction:
                pass
            else:
                raise AssertionError("PostgreSQL replica accepted a write")
            scalar(primary, sql.SQL("DELETE FROM {} WHERE id=1").format(table))
            wait_for("PostgreSQL deletion to replicate", lambda: scalar(
                replica, sql.SQL("SELECT count(*) FROM {}").format(table)
            ) == 0)
            if scalar(primary, "SELECT to_regclass('public.diseases')"):
                expected = scalar(primary, "SELECT count(*) FROM public.diseases")
                wait_for("disease count to match", lambda: scalar(
                    replica, "SELECT count(*) FROM public.diseases"
                ) == expected)
                print(f"PostgreSQL: {expected} diseases on primary and replica.", flush=True)
        finally:
            scalar(primary, sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
            wait_for("temporary schema cleanup", lambda: scalar(
                replica, "SELECT to_regnamespace(%s)", (schema,)
            ) is None)
        print("PASS PostgreSQL: streaming, insert/delete propagation, replica rejects writes.", flush=True)


def verify_mongo():
    with MongoClient(os.environ["MONGODB_URI"], serverSelectionTimeoutMS=10000) as client:
        status = client.admin.command("replSetGetStatus")
        assert sum(m["state"] == 1 for m in status["members"]) == 1
        assert sum(m["state"] == 2 for m in status["members"]) == 2
        name = "replication_check_" + uuid4().hex
        collection = client.disease_wiki_test.get_collection(
            name, write_concern=WriteConcern(w="majority", j=True)
        )
        nodes = [MongoClient(
            "mongodb://" + member["name"], directConnection=True,
            read_preference=ReadPreference.SECONDARY_PREFERRED,
            retryWrites=False, serverSelectionTimeoutMS=5000,
        ) for member in status["members"]]
        try:
            collection.insert_one({"_id": "probe", "value": 1})
            for member, node in zip(status["members"], nodes):
                target = node.disease_wiki_test[name]
                wait_for(f"MongoDB insert on {member['name']}", lambda: target.find_one({"_id": "probe"}) is not None)
                if member["state"] == 2:
                    try:
                        node.disease_wiki_test.command({
                            "insert": name, "documents": [{"_id": "forbidden"}],
                            "writeConcern": {"w": 1},
                        })
                    except (NotPrimaryError, OperationFailure) as error:
                        code = getattr(error, "code", None) or (error.details or {}).get("code")
                        if code not in (10107, 13435, 13436):
                            raise
                    else:
                        raise AssertionError("MongoDB secondary accepted a write")
            collection.delete_one({"_id": "probe"})
            expected = client[os.environ["MONGODB_DATABASE"]][os.environ["MONGODB_COLLECTION"]].count_documents({})
            for member, node in zip(status["members"], nodes):
                target = node.disease_wiki_test[name]
                wait_for(f"MongoDB deletion on {member['name']}", lambda: target.count_documents({}) == 0)
                observations = node[os.environ["MONGODB_DATABASE"]][os.environ["MONGODB_COLLECTION"]]
                wait_for(f"observation count on {member['name']}", lambda: observations.count_documents({}) == expected)
            print(f"MongoDB: {expected} observations on every member.", flush=True)
        finally:
            collection.drop()
            for node in nodes:
                node.close()
        print("PASS MongoDB: one primary, two secondaries, insert/delete propagation, secondaries reject writes.", flush=True)


if __name__ == "__main__":
    verify_postgres()
    verify_mongo()
