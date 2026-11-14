"""Optional real-engine checks; use isolated test services, never production data."""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

import pandas as pd
from fastapi import HTTPException
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from database.db import Base
from database import observations
from ETL import import_mdb
from models import disease_model as m
from routers import data
from schemas.disease_schema import UpdateDisease


def progress(database, message):
    print(f"\n    [REAL {database}] {message}", file=sys.stderr, flush=True)


class RealDatabaseTests(unittest.TestCase):
    @unittest.skipUnless(
        os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL is not configured"
    )
    def test_postgresql_rollback_and_write_isolation(self):
        url = make_url(os.environ["TEST_DATABASE_URL"])
        if url.get_backend_name() != "postgresql" or not (url.database or "").endswith(
            "_test"
        ):
            self.fail(
                "TEST_DATABASE_URL must target a PostgreSQL database ending in _test"
            )
        raw = create_engine(url)
        schema = "acid_" + uuid4().hex
        progress("PostgreSQL", f"Preparing temporary schema in {url.database}...")
        with raw.begin() as connection:
            connection.execute(CreateSchema(schema))
        try:
            engine = raw.execution_options(schema_translate_map={None: schema})
            Base.metadata.create_all(engine)
            Session = sessionmaker(bind=engine, autoflush=False)
            with Session() as first, Session() as second:
                disease = m.Disease(doid="DOID:990001", name="Original")
                first.add(disease)
                first.commit()
                disease_id = disease.disease_id
                first.rollback()
                progress(
                    "PostgreSQL",
                    f"Saved test disease {disease_id} with name='Original'.",
                )
                data._locked_disease(first, disease_id)
                second.execute(text("SET LOCAL lock_timeout = '100ms'"))
                progress(
                    "PostgreSQL",
                    "ISOLATION: connection A holds the lock; connection B tries the same record...",
                )
                with self.assertRaises(DBAPIError) as caught:
                    data._locked_disease(second, disease_id)
                self.assertEqual(caught.exception.orig.pgcode, "55P03")
                progress(
                    "PostgreSQL",
                    f"Verified: connection B was blocked (SQLSTATE {caught.exception.orig.pgcode}).",
                )
                second.rollback()
                first.rollback()
                progress(
                    "PostgreSQL",
                    "ATOMICITY: changing the name and adding a symptom, then forcing the save to fail...",
                )
                with patch.object(
                    second,
                    "commit",
                    side_effect=DBAPIError("commit", {}, Exception("failure")),
                ):
                    with self.assertRaises(HTTPException) as caught:
                        data.update_disease(
                            disease_id,
                            UpdateDisease(name="Not saved", symptoms=["Temporary"]),
                            second,
                        )
                    self.assertEqual(caught.exception.status_code, 503)
                # Another connection cannot see uncommitted writes, so also check
                # that the failed session actually ended and discarded its edits.
                transaction_open = second.in_transaction()
                restored_name = second.get(m.Disease, disease_id).name
                symptom_count = second.query(m.Symptom).count()
                self.assertFalse(transaction_open)
                self.assertEqual(restored_name, "Original")
                self.assertEqual(symptom_count, 0)
                progress(
                    "PostgreSQL",
                    f"Verified rollback: name={restored_name!r}, symptoms={symptom_count}, transaction_open={transaction_open}.",
                )
                second.rollback()  # End the verification reads before the next edit.
                first.expire_all()
                self.assertEqual(first.get(m.Disease, disease_id).name, "Original")
                self.assertEqual(first.query(m.Symptom).count(), 0)
                first.rollback()
                progress(
                    "PostgreSQL",
                    "Saving name='Committed', then opening a new connection...",
                )
                data.update_disease(disease_id, UpdateDisease(name="Committed"), second)
            with Session() as reconnected:
                saved_name = reconnected.get(m.Disease, disease_id).name
                remaining_symptoms = reconnected.query(m.Symptom).count()
                self.assertEqual(saved_name, "Committed")
                self.assertEqual(remaining_symptoms, 0)
                progress(
                    "PostgreSQL",
                    f"Verified reconnect: name={saved_name!r}, unwanted_symptoms={remaining_symptoms}. This does not test a server crash.",
                )
        finally:
            with raw.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
            raw.dispose()
            progress("PostgreSQL", "Temporary test schema removed.")

    @unittest.skipUnless(
        os.getenv("TEST_MONGODB_URI"), "TEST_MONGODB_URI is not configured"
    )
    def test_mongodb_durable_writes_revision_and_deletion(self):
        settings = {
            "MONGODB_URI": os.environ["TEST_MONGODB_URI"],
            "MONGODB_DATABASE": "disease_wiki_test",
            "MONGODB_COLLECTION": "acid_" + uuid4().hex,
        }
        frame = pd.DataFrame(
            [
                {
                    "doid": "DOID:990001",
                    "indicator_code": "TEST_CASES",
                    "indicator_name": "Test cases",
                    "location_type": "COUNTRY",
                    "location": "SGP",
                    "year": 2024,
                    "value": 10,
                    "source_provider": "WHO_GHO",
                    "source_observation_id": "1",
                }
            ]
        )
        with patch.dict(os.environ, settings), observations._collection() as collection:
            progress(
                "MongoDB",
                "Connecting to disease_wiki_test using a temporary collection...",
            )
            collection.database.client.admin.command("ping")
            progress("MongoDB", "Server responded to ping. Test data is synthetic.")
            try:
                self.assertEqual(
                    collection.write_concern.document, {"w": "majority", "j": True}
                )
                progress(
                    "MongoDB",
                    f"Verified requested write settings: {collection.write_concern.document}.",
                )
                progress("MongoDB", "Inserting one observation with value=10...")
                first = import_mdb.import_observations(frame, collection)
                self.assertEqual(first["inserted"], 1)
                progress(
                    "MongoDB", f"Verified insertion: new_records={first['inserted']}."
                )
                frame["value"] = 12
                progress(
                    "MongoDB",
                    "Reimporting the same source observation with value=12...",
                )
                revised = import_mdb.import_observations(frame, collection)
                count = collection.count_documents({})
                value = collection.find_one({})["value"]
                self.assertEqual(revised["inserted"], 0)
                self.assertEqual(count, 1)
                self.assertEqual(value, 12)
                progress(
                    "MongoDB",
                    f"Verified revision: stored_value={value}, stored_records={count}, new_records={revised['inserted']}.",
                )
                deleted = collection.delete_many({"doid": "DOID:990001"}).deleted_count
                self.assertEqual(deleted, 1)
                progress("MongoDB", f"Verified deletion: deleted_records={deleted}.")
            finally:
                collection.drop()
                progress("MongoDB", "Temporary test collection removed.")


if __name__ == "__main__":
    unittest.main()
