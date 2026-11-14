"""Failure/retry checks for the small transaction-safety changes."""

from unittest.mock import MagicMock, patch
import os
import sys
import unittest

import pandas as pd
from fastapi import HTTPException
from pymongo.errors import ConnectionFailure
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

import test_disease_crud as fixtures
from test_who_etl import Collection, ROW
from database import db as database, observations
from ETL import import_mdb
import import_disease as importer
from models import disease_model as m
from routers import data


def progress(message):
    print(f"\n    [OFFLINE: simulated failures] {message}", file=sys.stderr, flush=True)


class RecoveryTests(unittest.TestCase):
    setUp = fixtures.DiseaseCrudTests.setUp
    tearDown = fixtures.DiseaseCrudTests.tearDown

    def fail_cleanup(self):
        progress("Simulating MongoDB failure after the SQL disease deletion...")
        self.mongo.fail_delete = True
        result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertTrue(result["cleanup_pending"])
        self.db.close()
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        progress(
            f"Deletion reported cleanup_pending={result['cleanup_pending']}; opened a fresh SQL session."
        )

    def test_failure_survives_a_new_session_blocks_reimport_and_can_be_retried(self):
        self.fail_cleanup()
        self.assertIsNone(self.db.get(m.Disease, self.id))
        pending = data.pending_disease_cleanup(self.db)["items"]
        self.assertEqual(
            pending,
            [{"disease_id": self.id, "doid": "DOID:100"}],
        )
        progress(
            f"Verified fresh-session state: disease absent, pending_cleanup_records={len(pending)}."
        )
        with patch.object(importer, "get_disease") as lookup:
            with self.assertRaises(HTTPException) as caught:
                importer.import_disease(self.db, "DOID:100", include_medline=False)
            self.assertEqual(caught.exception.status_code, 409)
            lookup.assert_not_called()
            progress(
                f"Verified reimport blocked: HTTP {caught.exception.status_code}; external lookups={lookup.call_count}."
            )
        progress("Restoring MongoDB availability and retrying cleanup...")
        self.mongo.fail_delete = False
        result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertEqual(result["observations_deleted"], 2)
        self.assertFalse(result["cleanup_pending"])
        self.assertEqual(data.pending_disease_cleanup(self.db)["items"], [])
        self.assertEqual(
            data.delete_disease(self.id, "DOID:100", self.db)["observations_deleted"], 0
        )
        progress(
            f"Verified retry: deleted_records={result['observations_deleted']}, cleanup_pending={result['cleanup_pending']}; another retry removed nothing."
        )

    def test_failed_sql_delete_rolls_back_the_marker_too(self):
        progress("ATOMICITY: forcing SQL deletion to fail...")
        with patch.object(self.db, "commit", side_effect=SQLAlchemyError("Failure")):
            with self.assertRaises(HTTPException):
                data.delete_disease(self.id, "DOID:100", self.db)
        self.assertIsNotNone(self.db.get(m.Disease, self.id))
        self.assertIsNone(self.db.get(m.PendingDiseaseCleanup, "DOID:100"))
        self.assertEqual(self.mongo.delete_calls, [])
        progress(
            f"Verified rollback: original disease retained, no cleanup marker, MongoDB deletes={len(self.mongo.delete_calls)}."
        )

    def test_failed_completion_commit_keeps_a_retryable_marker(self):
        progress("Simulating a failure while saving cleanup completion...")
        real_commit = self.db.commit
        calls = 0

        def commit():
            nonlocal calls
            calls += 1
            if calls == 2:
                raise SQLAlchemyError("Completion not saved")
            real_commit()

        with patch.object(self.db, "commit", side_effect=commit):
            result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertTrue(result["cleanup_pending"])
        self.assertTrue(
            self.db.get(m.PendingDiseaseCleanup, "DOID:100").cleanup_pending
        )
        progress(
            f"Verified recovery state: cleanup_pending={result['cleanup_pending']} after the failed completion save."
        )
        result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertEqual(result["observations_deleted"], 0)
        self.assertFalse(result["cleanup_pending"])
        progress(
            f"Verified retry: deleted_records={result['observations_deleted']}, cleanup_pending={result['cleanup_pending']}."
        )

    def test_reimport_after_completion_cannot_be_deleted_by_an_old_retry(self):
        progress(
            "Deleting and reimporting the same DOID, then attempting an old deletion retry..."
        )
        data.delete_disease(self.id, "DOID:100", self.db)
        record = {
            "doid": "DOID:100",
            "name": "Reimported",
            "definition": "Reference",
            "source_url": "https://example.test/reference",
        }
        with patch.object(importer, "get_disease", return_value=record):
            result = importer.import_disease(self.db, "DOID:100", include_medline=False)
        self.assertTrue(result["created"])
        self.assertIsNone(self.db.get(m.PendingDiseaseCleanup, "DOID:100"))
        self.mongo.records.append({"doid": "DOID:100", "value": 99})
        with self.assertRaises(HTTPException):
            data.delete_disease(self.id, "DOID:100", self.db)
        self.assertIn({"doid": "DOID:100", "value": 99}, self.mongo.records)
        progress(
            f"Verified old retry rejected; new disease_id={result['disease_id']} and its new observation were preserved."
        )

    def test_unknown_delete_cannot_remove_arbitrary_observations(self):
        progress("Attempting deletion for an unknown disease...")
        with self.assertRaises(HTTPException) as caught:
            data.delete_disease(9999, "DOID:9999", self.db)
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(self.mongo.delete_calls, [])
        progress(
            f"Verified rejection: HTTP {caught.exception.status_code}, MongoDB deletes={len(self.mongo.delete_calls)}."
        )

    def test_another_completed_cleanup_is_not_repeated_after_sql_commit(self):
        progress("Simulating another cleanup finishing between the SQL steps...")
        real_commit = self.db.commit
        completed = False

        def commit():
            nonlocal completed
            real_commit()
            if not completed:
                completed = True
                self.mongo.delete_many({"doid": "DOID:100"})
                self.db.get(m.PendingDiseaseCleanup, "DOID:100").cleanup_pending = False
                real_commit()

        with patch.object(self.db, "commit", side_effect=commit):
            result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertFalse(result["cleanup_pending"])
        self.assertEqual(result["observations_deleted"], 0)
        self.assertEqual(len(self.mongo.delete_calls), 1)
        progress(
            f"Verified no repeated cleanup: total delete calls={len(self.mongo.delete_calls)}, this retry deleted={result['observations_deleted']}."
        )

    def test_import_rechecks_links_after_sql_commit_before_mongo_writes(self):
        progress("Simulating an indicator being removed between import steps...")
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
            progress(
                f"Verified import stopped: HTTP {caught.exception.status_code}, observation writes={write.call_count}."
            )


class TransactionTests(unittest.TestCase):
    def test_unexpected_request_error_rolls_back_and_closes_sql_session(self):
        progress("Simulating an unexpected request error...")
        session = MagicMock()
        with patch.object(database, "SessionLocal", return_value=session):
            dependency = database.get_db()
            self.assertIs(next(dependency), session)
            with self.assertRaises(ValueError):
                dependency.throw(ValueError("Unexpected application error"))
        session.rollback.assert_called_once()
        session.close.assert_called_once()
        progress(
            f"Verified cleanup calls: rollback={session.rollback.call_count}, close={session.close.call_count}."
        )

    def test_api_collection_requires_journalled_acknowledgement(self):
        progress(
            "Checking MongoDB write settings requested by the API (mocked client)..."
        )
        with patch.dict(
            os.environ, {"MONGODB_URI": "mongodb://127.0.0.1:27017"}
        ), patch("pymongo.MongoClient") as factory, patch.dict(
            observations._clients, clear=True
        ), patch.object(
            observations, "_last_write", None
        ):
            client = factory.return_value
            collection = client.__getitem__.return_value.__getitem__.return_value
            collection.with_options.return_value = collection
            with observations._collection() as actual:
                self.assertIs(actual, collection)
            concern = collection.with_options.call_args.kwargs["write_concern"]
            self.assertEqual(concern.document, {"w": "majority", "j": True})
            self.assertTrue(concern.acknowledged)
            self.assertEqual(factory.call_args.kwargs["timeoutMS"], 10000)
            progress(
                f"Verified requested settings: {concern.document}, acknowledged={concern.acknowledged}, timeout_ms={factory.call_args.kwargs['timeoutMS']}."
            )

    def test_import_requires_journalled_acknowledgement(self):
        progress(
            "Checking write settings requested by the importer (recording collection)..."
        )
        collection = Collection()
        import_mdb.import_observations(pd.DataFrame([ROW]), collection)
        self.assertEqual(
            collection.write_concern.document, {"w": "majority", "j": True}
        )
        progress(f"Verified importer settings: {collection.write_concern.document}.")

    def test_partial_live_import_can_be_retried_without_duplicate_ids(self):
        progress(
            "Importing 1,001 synthetic WHO rows and interrupting the second batch..."
        )

        class InterruptedCollection(Collection):
            fail = True

            def bulk_write(self, operations, **options):
                if self.fail and len(self.batches) == 1:
                    raise ConnectionFailure("Second batch failed")
                return super().bulk_write(operations, **options)

        collection = InterruptedCollection()
        frame = pd.DataFrame(
            [
                {**ROW, "source_provider": "WHO_GHO", "source_observation_id": str(i)}
                for i in range(1001)
            ]
        )
        with self.assertRaises(ConnectionFailure):
            import_mdb.import_observations(frame, collection)
        self.assertEqual(len(collection.records), 1000)
        progress(
            f"Verified interruption: stored_records={len(collection.records)}. Retrying the same input..."
        )
        collection.fail = False
        result = import_mdb.import_observations(frame, collection)
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(len(collection.records), 1001)
        self.assertEqual(len({row["_id"] for row in collection.records}), 1001)
        progress(
            f"Verified retry: new_records={result['inserted']}, total_records={len(collection.records)}, unique_ids={len({row['_id'] for row in collection.records})}."
        )


if __name__ == "__main__":
    unittest.main()
