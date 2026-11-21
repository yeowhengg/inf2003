"""Rubric: transactions (ACID) and consistency between PostgreSQL and MongoDB.

Both databases are real. A failure is simulated at a chosen moment by making an
SQL commit or a MongoDB call fail, or by deleting an indicator mid-import. Each
step is printed as it runs.
"""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import pandas as pd
from fastapi import HTTPException
from pymongo.errors import ConnectionFailure
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db_support
from db_support import ROW

from database import observations
from ETL import import_mdb
import import_disease as importer
from models import disease_model as m
from routers import data
from schemas.disease_schema import UpdateDisease


def progress(database, message):
    print(f"\n    [REAL {database}] {message}", file=sys.stderr, flush=True)


def failure_progress(message):
    print(f"\n    [SIMULATED FAILURE] {message}", file=sys.stderr, flush=True)


class AcidTests(db_support.DatabaseTestCase):
    def test_postgresql_rollback_and_write_isolation(self):
        self.use_postgres()
        progress("PostgreSQL", f"Prepared the temporary schema {self.schema}.")
        with self.Session() as first, self.Session() as second:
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
        with self.Session() as reconnected:
            saved_name = reconnected.get(m.Disease, disease_id).name
            remaining_symptoms = reconnected.query(m.Symptom).count()
            self.assertEqual(saved_name, "Committed")
            self.assertEqual(remaining_symptoms, 0)
            progress(
                "PostgreSQL",
                f"Verified reconnect: name={saved_name!r}, unwanted_symptoms={remaining_symptoms}. This does not test a server crash.",
            )

    def test_mongodb_durable_writes_revision_and_deletion(self):
        self.use_mongo()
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
        with observations._collection() as collection:
            progress(
                "MongoDB",
                f"Connected to {db_support.MONGO_DATABASE} using the temporary collection {collection.name}.",
            )
            collection.database.client.admin.command("ping")
            progress("MongoDB", "Server responded to ping. Test data is synthetic.")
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
            progress("MongoDB", f"Verified insertion: new_records={first['inserted']}.")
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

    def test_partial_live_import_can_be_retried_without_duplicate_ids(self):
        self.use_mongo()
        failure_progress(
            "Importing 1,001 synthetic WHO rows and interrupting the second batch..."
        )
        frame = pd.DataFrame(
            [
                {**ROW, "source_provider": "WHO_GHO", "source_observation_id": str(i)}
                for i in range(1001)
            ]
        )
        self.spy.fail_from["bulk_write"] = 2  # The second batch never reaches MongoDB.
        with self.assertRaises(ConnectionFailure):
            import_mdb.import_observations(frame, self.collection)
        stored = self.collection.count_documents({})
        self.assertEqual(stored, 1000)
        failure_progress(
            f"Verified interruption: stored_records={stored}. Retrying the same input..."
        )
        self.spy.fail_from.clear()
        result = import_mdb.import_observations(frame, self.collection)
        identifiers = {
            document["_id"] for document in self.collection.find({}, ["_id"])
        }
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(len(identifiers), 1001)
        failure_progress(
            f"Verified retry: new_records={result['inserted']}, total_records={len(identifiers)}, unique_ids={len(identifiers)}."
        )


class CrossDatabaseTests(db_support.DiseaseFixture):
    def fail_cleanup(self):
        failure_progress("Simulating MongoDB failure after the SQL disease deletion...")
        self.spy.fail.add("delete_many")
        result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertTrue(result["cleanup_pending"])
        self.db.close()
        self.db = self.new_session()
        failure_progress(
            f"Deletion reported cleanup_pending={result['cleanup_pending']}; opened a fresh SQL session."
        )

    def test_unavailable_mongo_prevents_initial_delete(self):
        self.offline_mongo()
        with self.assertRaises(HTTPException) as caught:
            data.delete_disease(self.id, "DOID:100", self.db)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertIsNotNone(self.db.get(m.Disease, self.id))
        self.assertEqual(len(self.documents()), 3)

    def test_statistics_failure_after_sql_delete_is_reported_and_retryable(self):
        self.spy.fail.add("delete_many")
        result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertTrue(result["deleted"])
        self.assertTrue(result["cleanup_pending"])
        self.assertIsNone(self.db.get(m.Disease, self.id))
        self.assertEqual(len(self.documents()), 3)
        self.spy.fail.remove("delete_many")
        retry = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertFalse(retry["cleanup_pending"])
        self.assertEqual(retry["observations_deleted"], 2)
        again = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertEqual(again["observations_deleted"], 0)

    def test_failure_survives_a_new_session_blocks_reimport_and_can_be_retried(self):
        self.fail_cleanup()
        self.assertIsNone(self.db.get(m.Disease, self.id))
        pending = data.pending_disease_cleanup(self.db)["items"]
        self.assertEqual(
            pending,
            [{"disease_id": self.id, "doid": "DOID:100"}],
        )
        failure_progress(
            f"Verified fresh-session state: disease absent, pending_cleanup_records={len(pending)}."
        )
        with patch.object(importer, "get_disease") as lookup:
            with self.assertRaises(HTTPException) as caught:
                importer.import_disease(self.db, "DOID:100", include_medline=False)
            self.assertEqual(caught.exception.status_code, 409)
            lookup.assert_not_called()
            failure_progress(
                f"Verified reimport blocked: HTTP {caught.exception.status_code}; external lookups={lookup.call_count}."
            )
        failure_progress("Restoring MongoDB availability and retrying cleanup...")
        self.spy.fail.remove("delete_many")
        result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertEqual(result["observations_deleted"], 2)
        self.assertFalse(result["cleanup_pending"])
        self.assertEqual(data.pending_disease_cleanup(self.db)["items"], [])
        self.assertEqual(
            data.delete_disease(self.id, "DOID:100", self.db)["observations_deleted"], 0
        )
        failure_progress(
            f"Verified retry: deleted_records={result['observations_deleted']}, cleanup_pending={result['cleanup_pending']}; another retry removed nothing."
        )

    def test_import_rechecks_links_after_sql_commit_before_mongo_writes(self):
        failure_progress(
            "Simulating an indicator being removed between import steps..."
        )
        frame = pd.DataFrame([{**ROW, "doid": "DOID:100", "indicator_code": "CASES"}])
        real_lock = data._locked_disease
        calls = 0

        def lock(db, disease_id):
            nonlocal calls
            calls += 1
            if calls == 2:
                db.query(m.DiseaseIndicator).filter_by(disease_id=disease_id).delete()
                db.commit()  # Model a deletion winning the gap between transactions.
            return real_lock(db, disease_id)

        with patch.object(data, "_locked_disease", side_effect=lock), patch.object(
            data, "load_mappings", side_effect=FileNotFoundError()
        ), patch.object(
            data, "download_observations", return_value=frame
        ), patch.object(
            data, "import_observations"
        ) as write:
            with self.assertRaises(HTTPException) as caught:
                data.import_statistics(self.id, self.db)
            self.assertEqual(caught.exception.status_code, 409)
            write.assert_not_called()
            failure_progress(
                f"Verified import stopped: HTTP {caught.exception.status_code}, observation writes={write.call_count}."
            )


if __name__ == "__main__":
    unittest.main()
