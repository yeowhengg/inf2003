"""WHO boundary checks: pagination, provenance, failures and source preference.

These fixtures model the documented GHO OData contract. They are test data,
not an assertion that a live WHO request has completed.
"""

import json
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from ETL import download_who as who
from ETL.import_mdb import prepare_records
from database.observations import _source_match

INDICATOR = {"IndicatorCode": "EXAMPLE", "IndicatorName": "Official WHO label"}
OBSERVATION = {
    "Id": 123,
    "IndicatorCode": "EXAMPLE",
    "SpatialDimType": "COUNTRY",
    "SpatialDim": "SGP",
    "TimeDimType": "YEAR",
    "TimeDim": 2024,
    "NumericValue": 10.5,
    "Low": 9,
    "High": 12,
    "Dim1Type": "SEX",
    "Dim1": "BTSX",
    "Dim2Type": "AGEGROUP",
    "Dim2": "AGEALL",
    "Value": "10.5 [9-12]",
    "TimeDimensionBegin": "2024-01-01T00:00:00Z",
}
MAPPING = pd.DataFrame(
    [{"doid": "DOID:123", "indicator_code": "EXAMPLE", "indicator_name": "Old label"}]
)


class DownloadTests(unittest.TestCase):
    def test_explicit_paging_does_not_stop_at_server_page_limit(self):
        with patch.object(
            who,
            "_request_json",
            side_effect=[{"value": [{"Id": 1}]}, {"value": [{"Id": 2}]}, {"value": []}],
        ) as read:
            self.assertEqual([r["Id"] for r in who._rows("EXAMPLE", "Id")], [1, 2])
        offsets = [
            parse_qs(urlsplit(call.args[0]).query)["$skip"][0]
            for call in read.call_args_list
        ]
        self.assertEqual(offsets, ["0", "1", "2"])

    def test_next_link_is_used_and_repeated_pages_fail(self):
        next_url = who.API + "EXAMPLE?$skiptoken=abc"
        with patch.object(
            who,
            "_request_json",
            side_effect=[
                {"value": [{"Id": 1}], "@odata.nextLink": next_url},
                {"value": []},
            ],
        ) as read:
            self.assertEqual(list(who._rows("EXAMPLE", "Id")), [{"Id": 1}])
            self.assertEqual(read.call_args_list[1].args[0], next_url)
        with patch.object(who, "_request_json", return_value={"value": [{"Id": 1}]}):
            with self.assertRaises(who.WhoSourceError):
                list(who._rows("EXAMPLE", "Id"))

    def test_normalisation_preserves_dimensions_ids_provenance_and_nulls(self):
        with patch.object(
            who,
            "_request_json",
            side_effect=[
                {"value": [INDICATOR]},
                {
                    "value": [
                        OBSERVATION,
                        {
                            **OBSERVATION,
                            "Id": 124,
                            "Dim1": "FMLE",
                            "NumericValue": None,
                        },
                    ]
                },
                {"value": []},
            ],
        ):
            frame = who.download_observations(MAPPING)
        records = prepare_records(frame)
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0]["indicator_name"], INDICATOR["IndicatorName"])
        self.assertEqual(records[0]["source_observation_id"], "123")
        self.assertEqual(records[0]["source_provider"], "WHO_GHO")
        self.assertEqual(records[0]["who_Dim2"], "AGEALL")
        self.assertEqual(records[1]["who_Dim1"], "FMLE")
        self.assertIsNone(records[1]["value"])
        self.assertEqual(frame.attrs["downloaded"], 2)
        self.assertTrue(records[0]["downloaded_at"])
        self.assertEqual(MAPPING.indicator_name.iloc[0], "Old label")

    def test_schema_changes_and_indicator_mismatch_are_not_silently_imported(self):
        for row in ({"Id": 1}, {**OBSERVATION, "IndicatorCode": "OTHER"}):
            with self.subTest(row=row), patch.object(
                who,
                "_request_json",
                side_effect=[{"value": [INDICATOR]}, {"value": [row]}],
            ):
                with self.assertRaises(who.WhoSourceError):
                    who.download_observations(MAPPING)

    def test_empty_indicator_has_no_successful_import(self):
        with patch.object(
            who, "_request_json", side_effect=[{"value": [INDICATOR]}, {"value": []}]
        ):
            with self.assertRaises(ValueError):
                who.download_observations(MAPPING)

    def test_unknown_indicator_is_rejected_before_observation_download(self):
        with patch.object(who, "_request_json", return_value={"value": []}) as read:
            with self.assertRaises(ValueError):
                who.download_observations(MAPPING)
            self.assertEqual(read.call_count, 1)

    def test_unsupported_years_are_reported_and_case_is_preserved(self):
        with patch.object(
            who,
            "_request_json",
            side_effect=[
                {"value": [INDICATOR]},
                {
                    "value": [
                        {**OBSERVATION, "TimeDim": "2020-2022"},
                        {
                            **OBSERVATION,
                            "Id": 125,
                            "SpatialDimType": "UNSDGREGION",
                            "SpatialDim": "UNSDG_OCEANIAexAUSNZL",
                        },
                    ]
                },
                {"value": []},
            ],
        ):
            frame = who.download_observations(MAPPING)
        self.assertEqual(frame.attrs["skipped"], 1)
        self.assertEqual(frame.location.iloc[0], "UNSDG_OCEANIAexAUSNZL")

    def test_search_returns_official_candidates_without_linking_diseases(self):
        with patch.object(
            who,
            "_rows",
            return_value=iter(
                [INDICATOR, {"IndicatorCode": "OTHER", "IndicatorName": "Unrelated"}]
            ),
        ):
            result = who.search_indicators("official label")
        self.assertEqual(result["total"], 1)
        self.assertEqual(result["items"][0]["indicator_code"], "EXAMPLE")
        self.assertNotIn("doid", result["items"][0])


class TransportTests(unittest.TestCase):
    def test_network_failures_retry_then_raise_clear_error(self):
        with patch.object(
            who, "urlopen", side_effect=URLError("offline")
        ) as opening, patch.object(who.time, "sleep"):
            with self.assertRaises(who.WhoSourceError):
                who._request_json(who.API + "Indicator")
        self.assertEqual(opening.call_count, 3)

    def test_incompatible_response_and_external_pagination_are_rejected(self):
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = json.dumps({"unexpected": []}).encode()
        with patch.object(who, "urlopen", return_value=response) as opening:
            with self.assertRaises(who.WhoSourceError):
                who._request_json(who.API + "Indicator")
            opening.reset_mock()
            with self.assertRaises(who.WhoSourceError):
                who._request_json("https://example.org/next-page")
            opening.assert_not_called()


class SourcePreferenceTests(unittest.TestCase):
    def test_live_source_excludes_only_matching_legacy_disease_indicator_pairs(self):
        collection = Mock()
        pair = {"doid": "DOID:123", "indicator_code": "EXAMPLE"}
        collection.aggregate.return_value = [{"_id": pair}]
        query = _source_match(collection, ["DOID:123", "DOID:999"])
        self.assertEqual(query["doid"], {"$in": ["DOID:123", "DOID:999"]})
        self.assertEqual(
            query["$or"], [{"source_provider": "WHO_GHO"}, {"$nor": [pair]}]
        )
        collection.aggregate.return_value = []
        self.assertNotIn("$or", _source_match(collection, "DOID:123"))


if __name__ == "__main__":
    unittest.main()
