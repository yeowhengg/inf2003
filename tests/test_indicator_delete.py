"""Deletion scope, persistent exclusions, shared indicators and cleanup retries."""

import unittest
from unittest.mock import patch

import pandas as pd
from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

import test_disease_crud as disease_crud
from models import disease_model as m
from routers import data
from schemas.disease_schema import ImportStatistics


class IndicatorDeleteTests(unittest.TestCase):
    setUp = disease_crud.DiseaseCrudTests.setUp
    tearDown = disease_crud.DiseaseCrudTests.tearDown

    def set_statistics(self):
        self.mongo.records = [
            {"doid": "DOID:100", "indicator_code": "CASES", "value": 1},
            {"doid": "DOID:100", "indicator_code": "CASES", "value": None},
            {"doid": "DOID:100", "indicator_code": "OTHER", "value": 2},
            {"doid": "DOID:200", "indicator_code": "CASES", "value": 3},
        ]

    def test_deletes_only_this_diseases_indicator_and_preserves_shared_catalogue(self):
        self.set_statistics()
        result = data.delete_disease_indicator(self.id, "CASES", self.db)
        self.assertFalse(result["cleanup_pending"])
        self.assertEqual(result["observations_deleted"], 2)
        self.assertEqual(
            self.mongo.delete_calls, [{"doid": "DOID:100", "indicator_code": "CASES"}]
        )
        self.assertEqual(
            self.mongo.records,
            [
                {"doid": "DOID:100", "indicator_code": "OTHER", "value": 2},
                {"doid": "DOID:200", "indicator_code": "CASES", "value": 3},
            ],
        )
        self.assertEqual(data.disease_details(self.id, self.db)["indicators"], [])
        self.assertEqual(
            len(data.disease_details(self.other_id, self.db)["indicators"]), 1
        )
        self.assertEqual(self.db.query(m.WhoIndicator).count(), 1)
        self.assertIsNotNone(self.db.get(m.Disease, self.id))
        self.assertFalse(
            self.db.get(m.DiseaseIndicatorExclusion, (self.id, "CASES")).cleanup_pending
        )

    def test_deleting_last_link_removes_unused_catalogue_entry(self):
        self.set_statistics()
        data.delete_disease_indicator(self.id, "CASES", self.db)
        data.delete_disease_indicator(self.other_id, "CASES", self.db)
        self.assertEqual(self.db.query(m.WhoIndicator).count(), 0)
        self.assertEqual(self.db.query(m.DiseaseIndicator).count(), 0)
        self.assertEqual(len(self.mongo.records), 1)
        self.assertEqual(self.mongo.records[0]["indicator_code"], "OTHER")

    def test_original_csv_cannot_silently_restore_a_deleted_indicator(self):
        self.set_statistics()
        data.delete_disease_indicator(self.id, "CASES", self.db)
        reviewed = pd.DataFrame(
            [
                {"doid": "DOID:100", "indicator_code": code}
                for code in ("CASES", "OTHER")
            ]
        )
        with patch.object(data, "load_mappings", return_value=reviewed):
            mapping = data._who_mappings(self.db.get(m.Disease, self.id), self.db, None)
        self.assertEqual(list(mapping.indicator_code), ["OTHER"])
        with patch.object(
            data, "load_mappings", return_value=reviewed.iloc[:1]
        ), patch.object(data, "download_observations") as download:
            with self.assertRaises(HTTPException) as caught:
                data.import_statistics(self.id, self.db)
            self.assertEqual(caught.exception.status_code, 422)
            download.assert_not_called()

    def test_explicit_selection_can_restore_a_deleted_indicator(self):
        self.set_statistics()
        data.delete_disease_indicator(self.id, "CASES", self.db)
        frame = pd.DataFrame(
            [
                {
                    "doid": "DOID:100",
                    "indicator_code": "CASES",
                    "indicator_name": "Reported cases",
                    "location_type": "COUNTRY",
                    "location": "SGP",
                    "year": 2024,
                    "value": 5,
                }
            ]
        )
        result = {"processed": 1, "inserted": 1, "existing": 0, "updated": 0}
        with patch.object(
            data, "download_observations", return_value=frame
        ), patch.object(data, "import_observations", return_value=result):
            data.import_statistics(
                self.id, self.db, ImportStatistics(indicator_code="CASES")
            )
        self.assertIsNone(self.db.get(m.DiseaseIndicatorExclusion, (self.id, "CASES")))
        self.assertEqual(len(data.disease_details(self.id, self.db)["indicators"]), 1)

    def test_mongo_failure_after_sql_commit_survives_reload_and_is_retryable(self):
        self.set_statistics()
        self.mongo.fail_delete = True
        result = data.delete_disease_indicator(self.id, "CASES", self.db)
        self.assertTrue(result["cleanup_pending"])
        self.db.expire_all()
        details = data.disease_details(self.id, self.db)
        self.assertEqual(details["pending_indicator_cleanup"], ["CASES"])
        self.assertEqual(details["indicators"], [])
        with patch.object(data, "download_observations") as download:
            with self.assertRaises(HTTPException) as caught:
                data.import_statistics(
                    self.id, self.db, ImportStatistics(indicator_code="CASES")
                )
            self.assertEqual(caught.exception.status_code, 422)
            download.assert_not_called()
        self.mongo.fail_delete = False
        retry = data.delete_disease_indicator(self.id, "CASES", self.db)
        self.assertEqual(retry["observations_deleted"], 2)
        self.assertFalse(retry["cleanup_pending"])
        self.assertEqual(
            data.disease_details(self.id, self.db)["pending_indicator_cleanup"], []
        )

    def test_sql_failure_rolls_back_the_removal_and_exclusion(self):
        self.set_statistics()
        with patch.object(
            self.db, "commit", side_effect=SQLAlchemyError("Commit failed")
        ):
            with self.assertRaises(HTTPException) as caught:
                data.delete_disease_indicator(self.id, "CASES", self.db)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(len(data.disease_details(self.id, self.db)["indicators"]), 1)
        self.assertIsNone(self.db.get(m.DiseaseIndicatorExclusion, (self.id, "CASES")))
        self.assertEqual(self.mongo.delete_calls, [])

    def test_offline_mongo_blocks_initial_removal(self):
        self.offline = True
        with self.assertRaises(HTTPException) as caught:
            data.delete_disease_indicator(self.id, "CASES", self.db)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(len(data.disease_details(self.id, self.db)["indicators"]), 1)

    def test_repeating_a_completed_delete_is_safe(self):
        self.set_statistics()
        data.delete_disease_indicator(self.id, "CASES", self.db)
        again = data.delete_disease_indicator(self.id, "CASES", self.db)
        self.assertFalse(again["cleanup_pending"])
        self.assertEqual(again["observations_deleted"], 0)
        self.assertEqual(len(self.mongo.delete_calls), 1)

    def test_invalid_missing_or_unlinked_indicators_do_not_delete_anything(self):
        for disease_id, code, status in (
            (9999, "CASES", 404),
            (self.id, "UNKNOWN", 404),
            (self.id, "../CASES", 422),
        ):
            with self.subTest(code=code), self.assertRaises(HTTPException) as caught:
                data.delete_disease_indicator(disease_id, code, self.db)
            self.assertEqual(caught.exception.status_code, status)
        self.assertEqual(self.mongo.delete_calls, [])

    def test_existing_database_gets_the_feature_table_without_reimport(self):
        m.DiseaseIndicatorExclusion.__table__.drop(bind=self.engine)
        data.delete_disease_indicator(self.id, "CASES", self.db)
        self.assertFalse(
            self.db.get(m.DiseaseIndicatorExclusion, (self.id, "CASES")).cleanup_pending
        )

    def test_deleting_disease_cascades_its_exclusions(self):
        self.set_statistics()
        data.delete_disease_indicator(self.id, "CASES", self.db)
        self.db.add(
            m.DiseaseIndicatorExclusion(
                disease_id=self.other_id, indicator_code="OTHER", cleanup_pending=False
            )
        )
        self.db.commit()
        data.delete_disease(self.id, "DOID:100", self.db)
        self.assertEqual(
            self.db.query(m.DiseaseIndicatorExclusion)
            .filter_by(disease_id=self.id)
            .count(),
            0,
        )
        self.assertEqual(
            self.db.query(m.DiseaseIndicatorExclusion)
            .filter_by(disease_id=self.other_id)
            .count(),
            1,
        )


if __name__ == "__main__":
    unittest.main()
