"""Reference-page updates and cross-database deletion without production writes."""

from contextlib import contextmanager
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from pydantic import ValidationError
from pymongo.errors import ConnectionFailure
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from database.db import Base
from models import disease_model as m
from routers import data
from schemas.disease_schema import UpdateDisease


class Observations:
    def __init__(self):
        self.records = [
            {"doid": "DOID:100", "value": 1},
            {"doid": "DOID:100", "value": 2},
            {"doid": "DOID:200", "value": 3},
        ]
        self.delete_calls = []
        self.fail_delete = False

    def count_documents(self, query, **kwargs):
        return sum(
            all(row.get(key) == value for key, value in query.items())
            for row in self.records
        )

    def delete_many(self, query):
        self.delete_calls.append(query)
        if self.fail_delete:
            raise ConnectionFailure("Disconnected after preflight")
        count = self.count_documents(query)
        self.records = [
            row
            for row in self.records
            if not all(row.get(key) == value for key, value in query.items())
        ]
        return SimpleNamespace(deleted_count=count)


class DiseaseCrudTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")

        @event.listens_for(self.engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine, autoflush=False)()
        disease = m.Disease(doid="DOID:100", name="Example disease")
        other = m.Disease(doid="DOID:200", name="Other disease")
        fever, cough = m.Symptom(name="Fever"), m.Symptom(name="Cough")
        contact = m.TransmissionMethod(
            name="Contact", description="Existing description"
        )
        cases = m.WhoIndicator(indicator_code="CASES", indicator_name="Reported cases")
        self.db.add_all([disease, other, fever, cough, contact, cases])
        self.db.flush()
        self.id, self.other_id = disease.disease_id, other.disease_id
        self.db.add_all(
            [
                m.DiseaseInformation(
                    disease_id=self.id,
                    definition="Original",
                    content_source="Disease Ontology",
                    treatment="Original treatment",
                    treatment_source="MedlinePlus",
                ),
                m.DiseaseInformation(
                    disease_id=self.other_id, definition="Other definition"
                ),
                m.DiseaseSymptom(disease_id=self.id, symptom_id=fever.symptom_id),
                m.DiseaseSymptom(disease_id=self.id, symptom_id=cough.symptom_id),
                m.DiseaseSymptom(disease_id=self.other_id, symptom_id=fever.symptom_id),
                m.DiseaseTransmission(
                    disease_id=self.id, transmission_id=contact.transmission_id
                ),
                m.DiseaseTransmission(
                    disease_id=self.other_id, transmission_id=contact.transmission_id
                ),
                m.DiseaseIndicator(disease_id=self.id, indicator_id=cases.indicator_id),
                m.DiseaseIndicator(
                    disease_id=self.other_id, indicator_id=cases.indicator_id
                ),
            ]
        )
        self.db.commit()
        self.mongo = Observations()
        self.offline = False

        @contextmanager
        def collection():
            if self.offline:
                raise HTTPException(503, "MongoDB unavailable")
            try:
                yield self.mongo
            except ConnectionFailure as exc:
                raise HTTPException(503, "MongoDB unavailable") from exc

        self.mongo_patch = patch.object(data, "_collection", collection)
        self.mongo_patch.start()

    def tearDown(self):
        self.mongo_patch.stop()
        self.db.close()
        self.engine.dispose()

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
        self.assertEqual(len(self.mongo.records), 3)

    def test_unchanged_text_preserves_attribution_and_blank_clears(self):
        data.update_disease(
            self.id, UpdateDisease(definition="Original", treatment=" "), self.db
        )
        info = self.db.get(m.DiseaseInformation, self.id)
        self.assertEqual(info.content_source, "Disease Ontology")
        self.assertIsNone(info.treatment)
        self.assertIsNone(info.treatment_source)

    def test_reference_info_is_created_if_missing(self):
        disease = m.Disease(doid="DOID:300", name="No details")
        self.db.add(disease)
        self.db.commit()
        result = data.update_disease(
            disease.disease_id, UpdateDisease(cause="A local explanation"), self.db
        )
        self.assertEqual(result["information"]["cause_source"], "Edited locally")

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

    def test_delete_cascades_owned_rows_and_preserves_shared_catalogues(self):
        # The supplied dump also has this legacy link, absent from the ORM.
        self.db.execute(
            text(
                "CREATE TABLE disease_treatments (disease_id INTEGER REFERENCES diseases(disease_id) ON DELETE CASCADE)"
            )
        )
        self.db.execute(
            text("INSERT INTO disease_treatments VALUES (:id)"), {"id": self.id}
        )
        self.db.commit()
        result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertFalse(result["cleanup_pending"])
        self.assertEqual(result["observations_deleted"], 2)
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
        self.assertEqual(self.mongo.records, [{"doid": "DOID:200", "value": 3}])

    def test_unavailable_mongo_prevents_initial_delete(self):
        self.offline = True
        with self.assertRaises(HTTPException) as caught:
            data.delete_disease(self.id, "DOID:100", self.db)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertIsNotNone(self.db.get(m.Disease, self.id))
        self.assertEqual(len(self.mongo.records), 3)

    def test_failed_sql_delete_keeps_reference_and_statistics(self):
        with patch.object(
            self.db, "commit", side_effect=SQLAlchemyError("Commit failed")
        ):
            with self.assertRaises(HTTPException) as caught:
                data.delete_disease(self.id, "DOID:100", self.db)
        self.assertEqual(caught.exception.status_code, 503)
        self.assertIsNotNone(self.db.get(m.Disease, self.id))
        self.assertEqual(self.mongo.delete_calls, [])

    def test_statistics_failure_after_sql_delete_is_reported_and_retryable(self):
        self.mongo.fail_delete = True
        result = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertTrue(result["deleted"])
        self.assertTrue(result["cleanup_pending"])
        self.assertIsNone(self.db.get(m.Disease, self.id))
        self.assertEqual(len(self.mongo.records), 3)
        self.mongo.fail_delete = False
        retry = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertFalse(retry["cleanup_pending"])
        self.assertEqual(retry["observations_deleted"], 2)
        again = data.delete_disease(self.id, "DOID:100", self.db)
        self.assertEqual(again["observations_deleted"], 0)

    def test_stale_identity_or_recreated_disease_cannot_delete_other_statistics(self):
        with self.assertRaises(HTTPException) as caught:
            data.delete_disease(self.id, "DOID:200", self.db)
        self.assertEqual(caught.exception.status_code, 409)
        with self.assertRaises(HTTPException) as caught:
            data.delete_disease(9999, "DOID:100", self.db)
        self.assertEqual(caught.exception.status_code, 404)
        self.assertEqual(self.mongo.delete_calls, [])

    def test_unknown_disease_update_is_404(self):
        with self.assertRaises(HTTPException) as caught:
            data.update_disease(9999, UpdateDisease(name="Missing"), self.db)
        self.assertEqual(caught.exception.status_code, 404)


class UpdateValidationTests(unittest.TestCase):
    def test_empty_invalid_and_identity_changes_are_rejected(self):
        for payload in (
            {},
            {"name": " "},
            {"name": None},
            {"name": "a" * 256},
            {"doid": "DOID:999"},
            {"symptoms": None},
            {"transmission": [""]},
            {"unexpected": "value"},
        ):
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                UpdateDisease.model_validate(payload)


if __name__ == "__main__":
    unittest.main()
