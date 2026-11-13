"""Check that the disease endpoint runs the shared ETL and saves SQL mappings."""

from contextlib import contextmanager
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import pandas as pd
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from database.db import Base
from models.disease_model import Disease, WhoIndicator, DiseaseIndicator
from routers import data
from schemas.disease_schema import ImportStatistics
from ETL.download_who import WhoSourceError
from ETL.prepare_mdb import NoWhoMapping
from ETL import download_who as who


class WhoEndpointTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        disease = Disease(doid="DOID:2841", name="asthma")
        self.db.add(disease)
        self.db.commit()
        self.disease_id = disease.disease_id
        self.frame = pd.DataFrame(
            [
                {
                    "doid": "DOID:2841",
                    "disease_name": "Old name",
                    "indicator_code": "EXAMPLE",
                    "indicator_name": "Example cases",
                    "relationship": "cases",
                    "relationship_type": "disease_measure",
                    "location_type": "COUNTRY",
                    "location": "SGP",
                    "year": 2024,
                    "value": 10,
                }
            ]
        )
        self.collection = Mock()
        self.collection.with_options.return_value = self.collection
        self.collection.bulk_write.return_value = SimpleNamespace(upserted_count=1)
        self.frame.attrs.update(
            source="WHO Global Health Observatory", downloaded=1, skipped=0
        )

        @contextmanager
        def collection():
            yield self.collection

        self.prepare = patch.object(
            data, "download_observations", return_value=self.frame
        )
        self.lookup = self.prepare.start()
        metadata = [
            "doid",
            "disease_name",
            "indicator_code",
            "indicator_name",
            "relationship",
            "relationship_type",
        ]
        self.mapping_patch = patch.object(
            data, "load_mappings", return_value=self.frame[metadata]
        )
        self.mappings = self.mapping_patch.start()
        self.mongo = patch.object(data, "_collection", collection)
        self.mongo.start()

    def tearDown(self):
        self.mongo.stop()
        self.prepare.stop()
        self.mapping_patch.stop()
        self.db.close()
        self.engine.dispose()

    def test_etl_import_links_indicators_and_can_be_repeated(self):
        result = data.import_statistics(self.disease_id, self.db)
        self.assertEqual(self.lookup.call_args.args[0].doid.iloc[0], "DOID:2841")
        self.assertEqual(result["source"], "WHO Global Health Observatory")
        self.assertEqual(result["downloaded"], 1)
        self.assertEqual(result["inserted"], 1)
        self.assertEqual(result["usable"], 1)
        self.assertEqual(self.frame.disease_name.iloc[0], "asthma")
        self.assertEqual(self.db.query(WhoIndicator).one().indicator_code, "EXAMPLE")
        self.assertEqual(self.db.query(DiseaseIndicator).one().relationship, "cases")
        self.collection.bulk_write.return_value = SimpleNamespace(upserted_count=0)
        again = data.import_statistics(self.disease_id, self.db)
        self.assertEqual(again["existing"], 1)
        self.assertEqual(self.db.query(DiseaseIndicator).count(), 1)

    def test_missing_mappings_do_not_download_or_write(self):
        for error in (FileNotFoundError(), NoWhoMapping("No reviewed mapping")):
            self.mappings.side_effect = error
            with self.assertRaises(HTTPException) as caught:
                data.import_statistics(self.disease_id, self.db)
            self.assertEqual(caught.exception.status_code, 422)
            self.assertIn("Find a WHO indicator", caught.exception.detail)
            self.assertEqual(self.db.query(WhoIndicator).count(), 0)
            self.collection.bulk_write.assert_not_called()
            self.lookup.assert_not_called()

    def test_who_failure_does_not_fall_back_to_snapshot_or_save_links(self):
        self.lookup.side_effect = WhoSourceError("WHO could not be reached")
        with self.assertRaises(HTTPException) as caught:
            data.import_statistics(self.disease_id, self.db)
        self.assertEqual(caught.exception.status_code, 502)
        self.assertEqual(self.db.query(WhoIndicator).count(), 0)
        self.collection.bulk_write.assert_not_called()

    def test_explicit_who_selection_saves_mapping_without_csv_and_can_be_reused(self):
        self.mappings.side_effect = FileNotFoundError()
        result = data.import_statistics(
            self.disease_id, self.db, ImportStatistics(indicator_code="EXAMPLE")
        )
        self.assertEqual(result["inserted"], 1)
        self.mappings.assert_not_called()
        self.assertEqual(
            self.lookup.call_args.args[0].indicator_code.iloc[0], "EXAMPLE"
        )
        self.assertEqual(self.db.query(DiseaseIndicator).count(), 1)
        data.import_statistics(self.disease_id, self.db)
        self.assertEqual(
            self.lookup.call_args.args[0].indicator_code.iloc[0], "EXAMPLE"
        )

    def test_invalid_who_measurement_does_not_save_links(self):
        self.frame["value"] = "invalid"
        with self.assertRaises(HTTPException) as caught:
            data.import_statistics(self.disease_id, self.db)
        self.assertEqual(caught.exception.status_code, 422)
        self.assertEqual(self.db.query(WhoIndicator).count(), 0)
        self.collection.bulk_write.assert_not_called()

    def test_download_to_database_flow_preserves_source_and_updates_on_retry(self):
        from test_who_etl import Collection

        self.collection = Collection()
        source = {
            "Id": 77,
            "IndicatorCode": "EXAMPLE",
            "SpatialDimType": "COUNTRY",
            "SpatialDim": "SGP",
            "TimeDim": 2024,
            "NumericValue": 10,
            "Dim1Type": "SEX",
            "Dim1": "BTSX",
        }

        def responses(value):
            return [
                {
                    "value": [
                        {"IndicatorCode": "EXAMPLE", "IndicatorName": "Official label"}
                    ]
                },
                {"value": [{**source, "NumericValue": value}]},
                {"value": []},
            ]

        with patch.object(
            data, "download_observations", who.download_observations
        ), patch.object(
            who, "_request_json", side_effect=responses(10) + responses(12)
        ):
            first = data.import_statistics(self.disease_id, self.db)
            second = data.import_statistics(self.disease_id, self.db)
        self.assertEqual(first["inserted"], 1)
        self.assertEqual(second["inserted"], 0)
        self.assertEqual(len(self.collection.records), 1)
        record = self.collection.records[0]
        self.assertEqual(record["value"], 12)
        self.assertEqual(record["source_provider"], "WHO_GHO")
        self.assertEqual(record["source_observation_id"], "77")
        self.assertEqual(record["who_Dim1"], "BTSX")
        self.assertTrue(record["downloaded_at"])
        self.assertEqual(
            self.db.query(WhoIndicator).one().indicator_name, "Official label"
        )
        self.assertEqual(self.db.query(DiseaseIndicator).count(), 1)

    def test_unknown_disease_does_not_run_etl(self):
        with self.assertRaises(HTTPException) as caught:
            data.import_statistics(self.disease_id + 1, self.db)
        self.assertEqual(caught.exception.status_code, 404)
        self.lookup.assert_not_called()


if __name__ == "__main__":
    unittest.main()
