"""Rubric: CRUD on the relational database (PostgreSQL).

Create imports a disease, Read searches and filters the catalogue, Update edits
a disease and its links, and Delete removes a disease or one of its indicators.
"""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import pandas as pd
from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parent))
import db_support

import import_disease as importer
from models import disease_model as m
from routers import data
from schemas.disease_schema import UpdateDisease

DISEASE = {
    "doid": "DOID:123456",
    "name": "Example disease",
    "definition": "Ontology definition.",
    "source_url": "https://www.ebi.ac.uk/ols4/ontologies/doid",
}
MEDLINE = {
    "definition": "Reference definition.",
    "cause": None,
    "diagnosis": None,
    "treatment": "Reference treatment.",
    "prevention": None,
    "source_url": "https://medlineplus.gov/example.html",
}


class PostgresCrudTests(db_support.DiseaseFixture):
    # Per-indicator statistics instead of the fixture's plain observations.
    observations = [
        {"doid": "DOID:100", "indicator_code": "CASES", "value": 1},
        {"doid": "DOID:100", "indicator_code": "CASES", "value": None},
        {"doid": "DOID:100", "indicator_code": "OTHER", "value": 2},
        {"doid": "DOID:200", "indicator_code": "CASES", "value": 3},
    ]

    def setUp(self):
        super().setUp()
        # The imports read these fixed source records instead of the internet.
        ontology = patch.object(importer, "get_disease", return_value=dict(DISEASE))
        medline = patch.object(importer, "get_medline", return_value=dict(MEDLINE))
        self.lookup = ontology.start()
        self.addCleanup(ontology.stop)
        self.reference = medline.start()
        self.addCleanup(medline.stop)

    # Create

    def test_import_saves_disease_and_reference_information(self):
        result = importer.import_disease(self.db, DISEASE["doid"])
        self.assertTrue(result["created"])
        disease = self.db.query(m.Disease).filter_by(doid=DISEASE["doid"]).one()
        info = self.db.get(m.DiseaseInformation, disease.disease_id)
        self.assertEqual(result["disease_id"], disease.disease_id)
        self.assertEqual(disease.doid, DISEASE["doid"])
        self.assertEqual(disease.name, DISEASE["name"])
        self.assertTrue(info.definition)
        self.assertEqual(info.treatment, MEDLINE["treatment"])
        self.assertEqual(info.source_url, MEDLINE["source_url"])

    def test_duplicate_preserves_curated_content_without_source_requests(self):
        first = importer.import_disease(self.db, DISEASE["doid"], include_medline=False)
        info = self.db.get(m.DiseaseInformation, first["disease_id"])
        info.definition = "Curated definition."
        self.db.commit()
        self.lookup.reset_mock()
        self.reference.reset_mock()
        second = importer.import_disease(self.db, DISEASE["doid"])
        self.assertFalse(second["created"])
        self.assertEqual(first["disease_id"], second["disease_id"])
        self.assertEqual(
            self.db.query(m.Disease).filter_by(doid=DISEASE["doid"]).count(), 1
        )
        self.assertEqual(
            self.db.get(m.DiseaseInformation, first["disease_id"]).definition,
            "Curated definition.",
        )
        self.lookup.assert_not_called()
        self.reference.assert_not_called()

    def test_database_failure_rolls_back_both_records(self):
        with patch.object(
            self.db, "commit", side_effect=SQLAlchemyError("Test failure")
        ):
            with self.assertRaises(HTTPException) as error:
                importer.import_disease(self.db, DISEASE["doid"])
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(
            self.db.query(m.Disease).filter_by(doid=DISEASE["doid"]).count(), 0
        )
        # Only the fixture's two diseases have reference information.
        self.assertEqual(self.db.query(m.DiseaseInformation).count(), 2)

    # Read

    def test_catalogue_search_letter_mortality_filters_and_pagination(self):
        # Added beside the fixture's "Example disease" and "Other disease",
        # whose only indicator link is not a mortality one.
        hepatitis = m.Disease(doid="DOID:301", name="Hepatitis_B")
        influenza = m.Disease(doid="DOID:302", name="influenza")
        measles = m.Disease(doid="DOID:303", name="Measles 100%")
        deaths = m.WhoIndicator(indicator_code="DEATHS", indicator_name="Deaths")
        rate = m.WhoIndicator(indicator_code="DEATH_RATE", indicator_name="Death rate")
        self.db.add_all([hepatitis, influenza, measles, deaths, rate])
        self.db.flush()
        # Two mortality links: a join instead of EXISTS would list influenza twice.
        self.db.add_all(
            [
                m.DiseaseIndicator(
                    disease_id=influenza.disease_id,
                    indicator_id=indicator.indicator_id,
                    relationship="mortality",
                )
                for indicator in (deaths, rate)
            ]
        )
        self.db.commit()

        def catalogue(q="", letter=None, mortality_only=False, page=1, page_size=20):
            # Called directly, the endpoint gets no FastAPI Query defaults.
            return data.list_diseases(
                q=q,
                letter=letter,
                mortality_only=mortality_only,
                page=page,
                page_size=page_size,
                db=self.db,
            )

        def names(**filters):
            return [item["name"] for item in catalogue(**filters)["items"]]

        self.assertEqual(names(q="DISEASE"), ["Example disease", "Other disease"])
        # % and _ are matched literally, not as ILIKE wildcards.
        self.assertEqual(names(q="%"), ["Measles 100%"])
        self.assertEqual(names(q="_"), ["Hepatitis_B"])
        self.assertEqual(names(letter="I"), ["influenza"])
        mortality = catalogue(mortality_only=True)
        self.assertEqual([item["name"] for item in mortality["items"]], ["influenza"])
        self.assertEqual(mortality["total"], 1)
        second_page = catalogue(page=2, page_size=2)
        self.assertEqual(
            [item["name"] for item in second_page["items"]],
            ["influenza", "Measles 100%"],
        )
        self.assertEqual(
            [second_page[key] for key in ("page", "page_size", "total", "pages")],
            [2, 2, 5, 3],
        )

    # Update

    def test_update_is_partial_and_marks_only_edited_sections(self):
        result = data.update_disease(
            self.id,
            UpdateDisease(name="New name", definition=" New definition "),
            self.db,
        )
        self.assertEqual(result["name"], "New name")
        self.assertEqual(result["doid"], "DOID:100")
        self.assertEqual(result["information"]["definition"], "New definition")
        self.assertEqual(result["information"]["definition_source"], "Edited locally")
        self.assertEqual(result["information"]["treatment"], "Original treatment")
        self.assertEqual(result["information"]["treatment_source"], "MedlinePlus")
        self.assertEqual(len(result["symptoms"]), 2)
        self.assertEqual(len(self.documents()), 4)

    def test_relationship_edits_reuse_shared_names_and_do_not_change_other_diseases(
        self,
    ):
        result = data.update_disease(
            self.id,
            UpdateDisease(
                symptoms=["fever", "New symptom", "FEVER"],
                transmission=["contact", "New method"],
            ),
            self.db,
        )
        self.assertEqual(set(result["symptoms"]), {"Fever", "New symptom"})
        self.assertEqual(
            {row["name"] for row in result["transmission"]}, {"Contact", "New method"}
        )
        self.assertEqual(self.db.query(m.Symptom).count(), 3)
        contact = self.db.query(m.TransmissionMethod).filter_by(name="Contact").one()
        self.assertEqual(contact.description, "Existing description")
        other = data.disease_details(self.other_id, self.db)
        self.assertEqual(other["symptoms"], ["Fever"])
        self.assertEqual([row["name"] for row in other["transmission"]], ["Contact"])
        data.update_disease(
            self.id, UpdateDisease(symptoms=[], transmission=[]), self.db
        )
        self.assertEqual(data.disease_details(self.id, self.db)["symptoms"], [])
        self.assertEqual(self.db.query(m.Symptom).count(), 3)

    def test_failed_update_rolls_back_content_and_relationship_changes(self):
        with patch.object(
            self.db, "commit", side_effect=SQLAlchemyError("Commit failed")
        ):
            with self.assertRaises(HTTPException) as caught:
                data.update_disease(
                    self.id,
                    UpdateDisease(
                        name="Not saved", definition="Changed", symptoms=["New symptom"]
                    ),
                    self.db,
                )
        self.assertEqual(caught.exception.status_code, 503)
        self.assertEqual(self.db.get(m.Disease, self.id).name, "Example disease")
        self.assertEqual(
            self.db.get(m.DiseaseInformation, self.id).definition, "Original"
        )
        self.assertEqual(self.db.query(m.Symptom).count(), 2)
        self.assertEqual(len(data.disease_details(self.id, self.db)["symptoms"]), 2)

    # Delete

    def test_delete_cascades_owned_rows_and_preserves_shared_catalogues(self):
        # The supplied dump also has this legacy link, absent from the ORM.
        self.db.execute(
            text(
                "CREATE TABLE disease_treatments (disease_id integer "
                "REFERENCES diseases(disease_id) ON DELETE CASCADE)"
            )
        )
        self.db.execute(
            text("INSERT INTO disease_treatments VALUES (:id)"), {"id": self.id}
        )
        self.db.commit()
        result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertFalse(result["cleanup_pending"])
        self.assertEqual(result["observations_deleted"], 3)
        self.assertIsNone(self.db.get(m.Disease, self.id))
        for model in (
            m.DiseaseInformation,
            m.DiseaseSymptom,
            m.DiseaseTransmission,
            m.DiseaseIndicator,
        ):
            self.assertEqual(
                self.db.query(model).filter_by(disease_id=self.id).count(), 0
            )
        self.assertEqual(
            self.db.execute(text("SELECT COUNT(*) FROM disease_treatments")).scalar(), 0
        )
        self.assertEqual(self.db.query(m.Symptom).count(), 2)
        self.assertEqual(self.db.query(m.TransmissionMethod).count(), 1)
        self.assertEqual(self.db.query(m.WhoIndicator).count(), 1)
        self.assertEqual(
            data.disease_details(self.other_id, self.db)["symptoms"], ["Fever"]
        )
        self.assertEqual(
            self.documents(),
            [{"doid": "DOID:200", "indicator_code": "CASES", "value": 3}],
        )

    def test_deletes_only_this_diseases_indicator_and_preserves_shared_catalogue(self):
        result = data.delete_disease_indicator(self.id, "CASES", self.db)
        self.assertFalse(result["cleanup_pending"])
        self.assertEqual(result["observations_deleted"], 2)
        self.assertEqual(
            self.spy.calls["delete_many"],
            [{"doid": "DOID:100", "indicator_code": "CASES"}],
        )
        self.assertEqual(
            self.documents(),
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
        data.delete_disease_indicator(self.id, "CASES", self.db)
        data.delete_disease_indicator(self.other_id, "CASES", self.db)
        self.assertEqual(self.db.query(m.WhoIndicator).count(), 0)
        self.assertEqual(self.db.query(m.DiseaseIndicator).count(), 0)
        remaining = self.documents()
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["indicator_code"], "OTHER")

    def test_original_csv_cannot_silently_restore_a_deleted_indicator(self):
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


if __name__ == "__main__":
    unittest.main()
