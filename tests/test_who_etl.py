"""Offline WHO ETL checks using CSV fixtures and a small recording collection."""

from copy import deepcopy
import importlib
import math
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import pandas as pd
from bson import ObjectId

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ETL import import_mdb

ROW = {
    "doid": "DOID:123",
    "disease_name": "Example",
    "indicator_code": "CASES",
    "indicator_name": "Reported cases",
    "location_type": "COUNTRY",
    "location": "SGP",
    "year": 2024,
    "value": 10,
    "low": None,
    "high": None,
    "comments": None,
}


def equal(left, right):
    return left == right or (
        isinstance(left, float)
        and isinstance(right, float)
        and math.isnan(left)
        and math.isnan(right)
    )


def matches(record, query):
    if "$or" in query:
        return any(matches(record, part) for part in query["$or"])
    for key, value in query.items():
        choices = (
            value["$in"] if isinstance(value, dict) and "$in" in value else [value]
        )
        if not any(equal(record.get(key), choice) for choice in choices):
            return False
    return True


class Collection:
    def __init__(self, records=()):
        self.records = deepcopy(list(records))
        self.indexes, self.batches = [], []
        self.write_concern = None

    def with_options(self, *, write_concern):
        self.write_concern = write_concern
        return self

    def create_index(self, keys, **options):
        self.indexes.append((keys, options))

    def bulk_write(self, operations, **options):
        self.batches.append(len(operations))
        inserted, modified = 0, 0
        for operation in operations:
            record = next(
                (
                    record
                    for record in self.records
                    if matches(record, operation._filter)
                ),
                None,
            )
            if record is None:
                values = operation._doc.get("$setOnInsert", operation._doc.get("$set"))
                self.records.append(
                    deepcopy({**operation._filter, **values})
                    if "$or" not in operation._filter
                    else deepcopy(values)
                )
                inserted += 1
            elif "$set" in operation._doc:
                values = operation._doc["$set"]
                modified += any(
                    not equal(record.get(key), value) for key, value in values.items()
                )
                record.update(deepcopy(values))
        return SimpleNamespace(upserted_count=inserted, modified_count=modified)


class MongoImportTests(unittest.TestCase):
    def test_repeat_import_preserves_unrelated_records_and_population_rows(self):
        collection = Collection([{**ROW, "_id": ObjectId(), "doid": "DOID:999"}])
        frame = pd.DataFrame([{**ROW, "sex": "MLE"}, {**ROW, "sex": "FMLE"}])
        first = import_mdb.import_observations(frame, collection)
        second = import_mdb.import_observations(frame, collection)
        self.assertEqual(
            first, {"processed": 2, "inserted": 2, "existing": 0, "updated": 0}
        )
        self.assertEqual(
            second, {"processed": 2, "inserted": 0, "existing": 2, "updated": 0}
        )
        self.assertEqual(len(collection.records), 3)
        self.assertEqual(collection.records[0]["doid"], "DOID:999")
        self.assertEqual(
            {record["sex"] for record in collection.records[1:]}, {"MLE", "FMLE"}
        )
        self.assertEqual(
            collection.indexes[0][1]["name"], "disease_indicator_location_year"
        )

    def test_existing_objectid_nan_and_missing_fields_match_without_overwrite(self):
        old = {
            **ROW,
            "_id": ObjectId(),
            "disease_name": "Old name",
            "indicator_name": "Old label",
            "low": float("nan"),
            "high": float("nan"),
            "comments": float("nan"),
        }
        collection = Collection([old])
        frame = pd.DataFrame([{**ROW, "population": None, "high": float("inf")}])
        result = import_mdb.import_observations(frame, collection)
        self.assertEqual(result["inserted"], 0)
        self.assertEqual(len(collection.records), 1)
        self.assertEqual(collection.records[0]["_id"], old["_id"])
        self.assertEqual(collection.records[0]["disease_name"], "Old name")

    def test_numeric_types_and_missing_values_are_normalised(self):
        frame = pd.DataFrame(
            [
                {
                    **ROW,
                    "year": "2024",
                    "value": "10",
                    "low": float("nan"),
                    "high": float("inf"),
                }
            ]
        )
        record = import_mdb.prepare_records(frame)[0]
        self.assertIs(type(record["year"]), int)
        self.assertIs(type(record["value"]), float)
        self.assertIsNone(record["low"])
        self.assertIsNone(record["high"])

    def test_all_rows_are_validated_before_writes(self):
        for invalid in (
            {"year": 2024.5},
            {"year": None},
            {"value": "invalid"},
            {"location": ""},
        ):
            collection = Collection()
            with self.assertRaises(ValueError):
                import_mdb.import_observations(
                    pd.DataFrame([ROW, {**ROW, **invalid}]), collection
                )
            self.assertEqual(collection.indexes, [])
            self.assertEqual(collection.batches, [])
        with self.assertRaises(ValueError):
            import_mdb.import_observations(
                pd.DataFrame([ROW]).drop(columns="indicator_code"), Collection()
            )

    def test_importing_module_performs_no_io(self):
        with patch(
            "pandas.read_csv", side_effect=AssertionError("Unexpected file read")
        ), patch(
            "pymongo.MongoClient", side_effect=AssertionError("Unexpected connection")
        ):
            importlib.reload(import_mdb)

    def test_who_revision_updates_source_id_and_keeps_other_populations_and_legacy(
        self,
    ):
        collection = Collection([ROW])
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
            import_mdb.import_observations(frame, collection)["inserted"], 2
        )
        frame.loc[0, "value"] = 12
        frame["downloaded_at"] = "2026-02-01"
        result = import_mdb.import_observations(frame, collection)
        self.assertEqual(result["inserted"], 0)
        self.assertEqual(result["updated"], 2)
        self.assertEqual(len(collection.records), 3)
        self.assertEqual(collection.records[0], ROW)
        self.assertEqual(collection.records[1]["value"], 12)
        self.assertEqual(collection.records[2]["value"], 10)
        broken = frame.drop(columns="source_observation_id")
        empty = Collection()
        with self.assertRaises(ValueError):
            import_mdb.import_observations(broken, empty)
        self.assertEqual(empty.batches, [])


class PreparationTests(unittest.TestCase):
    def setUp(self):
        from ETL.prepare_mdb import prepare_observations

        self.prepare = prepare_observations
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.who = Path(self.folder.name) / "who.csv"
        self.mapping = Path(self.folder.name) / "mapping.csv"
        self.write_sources()

    def write_sources(self, who=None, mapping=None):
        pd.DataFrame(
            who
            if who is not None
            else [
                {
                    key: value
                    for key, value in {**ROW, "sex": sex}.items()
                    if key not in {"doid", "disease_name"}
                }
                for sex in ("MLE", "FMLE")
            ]
        ).to_csv(self.who, index=False)
        pd.DataFrame(
            mapping
            if mapping is not None
            else [
                {
                    "doid": doid,
                    "disease_name": "Example",
                    "indicator_code": "CASES",
                    "indicator_name": "Reported cases",
                }
                for doid in ("DOID:123", "DOID:999")
            ]
        ).to_csv(self.mapping, index=False)

    def test_exact_disease_filter_and_overlapping_names_preserve_dimensions(self):
        frame = self.prepare(self.who, self.mapping, doid="DOID:123")
        self.assertEqual(len(frame), 2)
        self.assertEqual(set(frame["doid"]), {"DOID:123"})
        self.assertEqual(set(frame["sex"]), {"MLE", "FMLE"})
        self.assertEqual(set(frame["indicator_name"]), {"Reported cases"})

    def test_csv_measurements_preserve_float_precision_for_existing_records(self):
        value = 0.10000000000000002
        self.write_sources(who=[{**ROW, "value": value}])
        frame = self.prepare(self.who, self.mapping, doid="DOID:123")
        self.assertEqual(import_mdb.prepare_records(frame)[0]["value"], value)

    def test_published_location_codes_keep_their_original_case(self):
        location = "UNSDG_OCEANIAexAUSNZL"
        self.write_sources(
            who=[{**ROW, "location_type": "UNSDGREGION", "location": location}]
        )
        frame = self.prepare(self.who, self.mapping, doid="DOID:123")
        self.assertEqual(frame.iloc[0]["location"], location)

    def test_missing_mapping_missing_columns_and_invalid_year_fail(self):
        with self.assertRaises(ValueError):
            self.prepare(self.who, self.mapping, doid="DOID:404")
        for change in ("missing_column", "invalid_year", "no_matching_rows"):
            frame = pd.read_csv(self.who)
            if change == "missing_column":
                frame = frame.drop(columns="location")
            elif change == "invalid_year":
                frame["year"] = 2024.5
            else:
                frame["indicator_code"] = "UNMAPPED"
            frame.to_csv(self.who, index=False)
            with self.assertRaises(ValueError):
                self.prepare(self.who, self.mapping, doid="DOID:123")
            self.write_sources()

    def test_conflicting_mapping_rows_fail(self):
        self.write_sources(
            mapping=[
                {
                    "doid": "DOID:123",
                    "indicator_code": "CASES",
                    "relationship": relationship,
                }
                for relationship in ("cases", "mortality")
            ]
        )
        with self.assertRaises(ValueError):
            self.prepare(self.who, self.mapping, doid="DOID:123")


if __name__ == "__main__":
    unittest.main()
