"""Rubric: the NoSQL database (MongoDB) and the WHO ETL that fills it.

WHO's responses are fixed test data; every write and query runs on a temporary
MongoDB collection, and the indicator links on a temporary PostgreSQL schema.
"""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import pandas as pd
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db_support
from db_support import ROW

from database.observations import _source_match, get_statistics
from ETL import download_who as who, import_mdb
from ETL.download_who import WhoSourceError
from models.disease_model import Disease, WhoIndicator, DiseaseIndicator
from routers import data


class WhoImportTests(db_support.DatabaseTestCase):
    def setUp(self):
        self.use_postgres()
        self.use_mongo()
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
        self.frame.attrs.update(
            source="WHO Global Health Observatory", downloaded=1, skipped=0
        )
        prepare = patch.object(data, "download_observations", return_value=self.frame)
        self.lookup = prepare.start()
        self.addCleanup(prepare.stop)
        metadata = [
            "doid",
            "disease_name",
            "indicator_code",
            "indicator_name",
            "relationship",
            "relationship_type",
        ]
        mapping = patch.object(data, "load_mappings", return_value=self.frame[metadata])
        mapping.start()
        self.addCleanup(mapping.stop)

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
        again = data.import_statistics(self.disease_id, self.db)
        self.assertEqual(again["existing"], 1)
        self.assertEqual(len(self.documents()), 1)
        self.assertEqual(self.db.query(DiseaseIndicator).count(), 1)

    def test_who_failure_does_not_fall_back_to_snapshot_or_save_links(self):
        self.lookup.side_effect = WhoSourceError("WHO could not be reached")
        with self.assertRaises(HTTPException) as caught:
            data.import_statistics(self.disease_id, self.db)
        self.assertEqual(caught.exception.status_code, 502)
        self.assertEqual(self.db.query(WhoIndicator).count(), 0)
        self.assertEqual(self.spy.calls["bulk_write"], [])

    def test_download_to_database_flow_preserves_source_and_updates_on_retry(self):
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
        stored = self.documents()
        self.assertEqual(len(stored), 1)
        record = stored[0]
        self.assertEqual(record["value"], 12)
        self.assertEqual(record["source_provider"], "WHO_GHO")
        self.assertEqual(record["source_observation_id"], "77")
        self.assertEqual(record["who_Dim1"], "BTSX")
        self.assertTrue(record["downloaded_at"])
        self.assertEqual(
            self.db.query(WhoIndicator).one().indicator_name, "Official label"
        )
        self.assertEqual(self.db.query(DiseaseIndicator).count(), 1)


class ObservationTests(db_support.DatabaseTestCase):
    def test_who_revision_updates_source_id_and_keeps_other_populations_and_legacy(
        self,
    ):
        self.use_mongo([ROW])
        frame = pd.DataFrame(
            [
                {
                    **ROW,
                    "source_provider": "WHO_GHO",
                    "source_observation_id": source_id,
                    "who_Dim1": sex,
                    "downloaded_at": "2026-01-01",
                }
                for source_id, sex in (("1", "MLE"), ("2", "FMLE"))
            ]
        )
        self.assertEqual(
            import_mdb.import_observations(frame, self.collection)["inserted"], 2
        )
        frame.loc[0, "value"] = 12
        frame["downloaded_at"] = "2026-02-01"
        result = import_mdb.import_observations(frame, self.collection)
        self.assertEqual(result["inserted"], 0)
        self.assertEqual(result["updated"], 2)
        self.assertEqual(len(self.documents()), 3)
        # The legacy snapshot row is kept untouched beside the downloaded rows.
        self.assertEqual(self.documents({"source_provider": {"$exists": False}}), [ROW])
        self.assertEqual(
            self.collection.find_one({"source_observation_id": "1"})["value"], 12
        )
        self.assertEqual(
            self.collection.find_one({"source_observation_id": "2"})["value"], 10
        )
        broken = frame.drop(columns="source_observation_id")
        with self.assertRaises(ValueError):
            import_mdb.import_observations(broken, self.collection)
        self.assertEqual(len(self.documents()), 3)

    def test_all_rows_are_validated_before_writes(self):
        self.use_mongo()
        for invalid in (
            {"year": 2024.5},
            {"year": None},
            {"value": "invalid"},
            {"location": ""},
        ):
            with self.assertRaises(ValueError):
                import_mdb.import_observations(
                    pd.DataFrame([ROW, {**ROW, **invalid}]), self.collection
                )
        with self.assertRaises(ValueError):
            import_mdb.import_observations(
                pd.DataFrame([ROW]).drop(columns="indicator_code"), self.collection
            )
        self.assertEqual(self.spy.calls["create_index"], [])
        self.assertEqual(self.spy.calls["bulk_write"], [])
        self.assertEqual(self.documents(), [])

    def test_live_source_excludes_only_matching_legacy_disease_indicator_pairs(self):
        self.use_mongo(
            [
                # One downloaded row, and the legacy snapshot it supersedes.
                {"doid": "DOID:123", "indicator_code": "EXAMPLE", "value": 1},
                {
                    "doid": "DOID:123",
                    "indicator_code": "EXAMPLE",
                    "value": 2,
                    "source_provider": "WHO_GHO",
                },
                # A disease whose only rows are legacy snapshot rows.
                {"doid": "DOID:999", "indicator_code": "OTHER", "value": 3},
            ]
        )
        pair = {"doid": "DOID:123", "indicator_code": "EXAMPLE"}
        query = _source_match(self.collection, ["DOID:123", "DOID:999"])
        self.assertEqual(query["doid"], {"$in": ["DOID:123", "DOID:999"]})
        self.assertEqual(
            query["$or"], [{"source_provider": "WHO_GHO"}, {"$nor": [pair]}]
        )
        self.assertNotIn("$or", _source_match(self.collection, "DOID:999"))

    def test_statistics_flag_repeated_measurement_keys_as_ambiguous(self):
        key = {
            "doid": "DOID:10763",
            "indicator_code": "NCD_HYP_CONTROL_A",
            "indicator_name": "Hypertension effective treatment coverage (%)",
            "location_type": "COUNTRY",
            "location": "PRY",
            "year": 2010,
        }
        # The wiki's data has these three values for hypertension in PRY in 2010.
        self.use_mongo(
            [{**key, "value": value} for value in (13.7, 4.9, 8.9)]
            + [{**key, "year": 2011, "value": 14.2}]
        )
        items = get_statistics("DOID:10763")["items"]
        self.assertEqual(len(items), 2)  # one row per measurement key
        by_year = {item["year"]: item for item in items}
        repeated, unique = by_year[2010], by_year[2011]
        self.assertTrue(repeated["ambiguous"])
        self.assertEqual(repeated["record_count"], 3)
        self.assertIsNone(repeated["value"])  # neither one value nor an average
        self.assertFalse(unique["ambiguous"])
        self.assertEqual(unique["record_count"], 1)
        self.assertEqual(unique["value"], 14.2)


if __name__ == "__main__":
    unittest.main()
