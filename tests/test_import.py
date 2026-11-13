"""Small offline checks: python -m unittest discover -s tests -v."""

from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
import import_disease as importer
from database.db import Base
from models.disease_model import Disease, DiseaseInformation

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


class DiseaseImportTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        Base.metadata.create_all(self.engine)
        self.db = sessionmaker(bind=self.engine)()
        self.ontology = patch.object(
            importer, "get_disease", return_value=dict(DISEASE)
        )
        self.medline = patch.object(importer, "get_medline", return_value=dict(MEDLINE))
        self.lookup = self.ontology.start()
        self.reference = self.medline.start()

    def tearDown(self):
        self.medline.stop()
        self.ontology.stop()
        self.db.close()
        self.engine.dispose()

    def test_import_saves_disease_and_reference_information(self):
        result = importer.import_disease(self.db, DISEASE["doid"])
        self.assertTrue(result["created"])
        disease = self.db.query(Disease).one()
        info = self.db.query(DiseaseInformation).one()
        self.assertEqual(result["disease_id"], disease.disease_id)
        self.assertEqual(disease.doid, DISEASE["doid"])
        self.assertEqual(disease.name, DISEASE["name"])
        self.assertTrue(info.definition)
        self.assertEqual(info.treatment, MEDLINE["treatment"])
        self.assertEqual(info.source_url, MEDLINE["source_url"])

    def test_duplicate_preserves_curated_content_without_source_requests(self):
        first = importer.import_disease(self.db, DISEASE["doid"], include_medline=False)
        info = self.db.query(DiseaseInformation).one()
        info.definition = "Curated definition."
        self.db.commit()
        self.lookup.reset_mock()
        self.reference.reset_mock()
        second = importer.import_disease(self.db, DISEASE["doid"])
        self.assertFalse(second["created"])
        self.assertEqual(first["disease_id"], second["disease_id"])
        self.assertEqual(self.db.query(Disease).count(), 1)
        self.assertEqual(
            self.db.query(DiseaseInformation).one().definition, "Curated definition."
        )
        self.lookup.assert_not_called()
        self.reference.assert_not_called()

    def test_optional_medline_failure_still_imports_ontology(self):
        self.reference.side_effect = HTTPException(502, "MedlinePlus unavailable")
        result = importer.import_disease(self.db, DISEASE["doid"])
        self.assertTrue(result["created"])
        self.assertTrue(result["notes"])
        info = self.db.query(DiseaseInformation).one()
        self.assertEqual(info.definition, DISEASE["definition"])
        self.assertIsNone(info.treatment)

    def test_ontology_failure_does_not_write_partial_records(self):
        self.lookup.side_effect = HTTPException(502, "Disease Ontology unavailable")
        with self.assertRaises(HTTPException):
            importer.import_disease(self.db, DISEASE["doid"])
        self.assertEqual(self.db.query(Disease).count(), 0)
        self.assertEqual(self.db.query(DiseaseInformation).count(), 0)
        self.reference.assert_not_called()

    def test_medline_can_be_skipped(self):
        result = importer.import_disease(
            self.db, DISEASE["doid"], include_medline=False
        )
        self.assertTrue(result["created"])
        self.reference.assert_not_called()
        self.assertEqual(
            self.db.query(DiseaseInformation).one().definition, DISEASE["definition"]
        )

    def test_database_failure_rolls_back_both_records(self):
        with patch.object(
            self.db, "commit", side_effect=SQLAlchemyError("Test failure")
        ):
            with self.assertRaises(HTTPException) as error:
                importer.import_disease(self.db, DISEASE["doid"])
        self.assertEqual(error.exception.status_code, 503)
        self.assertEqual(self.db.query(Disease).count(), 0)
        self.assertEqual(self.db.query(DiseaseInformation).count(), 0)


class SourceParsingTests(unittest.TestCase):
    def test_prose_does_not_hide_the_next_question_heading(self):
        sections = importer.split_sections(
            "What is asthma?<p>Symptoms can change over time.</p>"
            "What causes asthma?<p>A cause.</p>"
            "Who is at risk for asthma?<p>A risk group.</p>"
            "How is asthma diagnosed?<p>A diagnosis.</p>"
        )
        self.assertEqual(sections["cause"], "A cause.")
        self.assertEqual(sections["diagnosis"], "A diagnosis.")

    def test_plain_text_and_reference_sections(self):
        self.assertEqual(
            importer.plain_text("A <b>reference</b> &amp; source."),
            "A reference & source.",
        )
        sections = importer.split_sections(
            "What is asthma?<p>A definition.</p>What causes asthma?<p>A cause.</p>"
            "How is asthma diagnosed?<p>A diagnosis.</p>How is asthma treated?<p>A treatment.</p>"
            "Can asthma be prevented?<p>A prevention.</p>"
        )
        self.assertEqual(sections["definition"], "A definition.")
        self.assertEqual(sections["cause"], "A cause.")
        self.assertEqual(sections["diagnosis"], "A diagnosis.")
        self.assertEqual(sections["treatment"], "A treatment.")
        self.assertEqual(sections["prevention"], "A prevention.")

    def test_exact_medline_title_wins_over_related_search_result(self):
        xml = b"""<nlmSearchResult><list>
        <document url="https://medlineplus.gov/asthmainchildren.html">
          <content name="title">Asthma in Children</content>
          <content name="FullSummary">Related topic.</content></document>
        <document url="https://medlineplus.gov/asthma.html">
          <content name="title">&lt;span&gt;Asthma&lt;/span&gt;</content>
          <content name="FullSummary">What is asthma? A definition.</content></document>
        </list></nlmSearchResult>"""
        with patch.object(importer, "read_source", return_value=xml):
            result = importer.get_medline("asthma")
        self.assertEqual(result["source_url"], "https://medlineplus.gov/asthma.html")

    def test_unmatched_medline_topic_is_not_imported(self):
        xml = b"""<nlmSearchResult><list><document url="https://medlineplus.gov/asthmainchildren.html">
        <content name="title">Asthma in Children</content>
        <content name="FullSummary">A related topic.</content></document></list></nlmSearchResult>"""
        with patch.object(importer, "read_source", return_value=xml):
            self.assertIsNone(importer.get_medline("asthma"))

    def test_exact_medline_alternate_title_is_accepted(self):
        xml = b"""<nlmSearchResult><list><document url="https://medlineplus.gov/example.html">
        <content name="title">Another official name</content>
        <content name="altTitle">Example Disease</content>
        <content name="FullSummary">What is example disease? A definition.</content>
        </document></list></nlmSearchResult>"""
        with patch.object(importer, "read_source", return_value=xml):
            result = importer.get_medline("example disease")
        self.assertEqual(result["source_url"], "https://medlineplus.gov/example.html")


if __name__ == "__main__":
    unittest.main()
