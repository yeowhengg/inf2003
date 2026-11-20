"""Database rules: CHECK constraints, case-insensitive unique names, the
disease_summary view and the MongoDB $jsonSchema validator.

The rules are tested on real PostgreSQL and MongoDB servers, because SQLite does
not behave like PostgreSQL. Like tests/test_acid_integration.py, these tests are
skipped unless TEST_DATABASE_URL (a PostgreSQL database ending in _test) or
TEST_MONGODB_URI is set. They create a temporary schema or collection and remove
it afterwards.

One offline test checks that the featured-disease endpoint reads its counts
from the view, in the same temporary SQLite database as the other offline tests.
"""

import os
from pathlib import Path
import sys
import unittest
from uuid import uuid4

from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from database.db import Base
from models import disease_model as m
from routers import data
import setup_db

UNIQUE_VIOLATION, CHECK_VIOLATION = "23505", "23514"


def seed(db):
    """Two diseases: one with symptoms, a transmission method and two indicators."""
    linked = m.Disease(doid="DOID:990101", name="Linked disease")
    empty = m.Disease(doid="DOID:990102", name="Empty disease")
    fever, cough = m.Symptom(name="Fever"), m.Symptom(name="Cough")
    contact = m.TransmissionMethod(name="Contact")
    deaths = m.WhoIndicator(indicator_code="TEST_DEATHS", indicator_name="Deaths")
    cases = m.WhoIndicator(indicator_code="TEST_CASES", indicator_name="Cases")
    db.add_all([linked, empty, fever, cough, contact, deaths, cases])
    db.flush()
    db.add_all(
        [
            m.DiseaseSymptom(disease_id=linked.disease_id, symptom_id=fever.symptom_id),
            m.DiseaseSymptom(disease_id=linked.disease_id, symptom_id=cough.symptom_id),
            m.DiseaseTransmission(
                disease_id=linked.disease_id, transmission_id=contact.transmission_id
            ),
            m.DiseaseIndicator(
                disease_id=linked.disease_id,
                indicator_id=deaths.indicator_id,
                relationship="mortality",
                relationship_type="disease_measure",
            ),
            m.DiseaseIndicator(
                disease_id=linked.disease_id,
                indicator_id=cases.indicator_id,
                relationship="cases",
                relationship_type="disease_measure",
            ),
        ]
    )
    db.commit()
    return linked.disease_id, empty.disease_id


class FeaturedCountsTest(unittest.TestCase):
    def test_featured_diseases_read_mortality_counts_from_view(self):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        with sessionmaker(bind=engine)() as db:
            linked, empty = seed(db)
            items = data.featured_diseases(db)["items"]
        counts = {item["disease_id"]: item["mortality_indicator_count"] for item in items}
        self.assertEqual(counts, {linked: 1, empty: 0})


@unittest.skipUnless(os.getenv("TEST_DATABASE_URL"), "TEST_DATABASE_URL is not configured")
class PostgresRulesTests(unittest.TestCase):
    def setUp(self):
        url = make_url(os.environ["TEST_DATABASE_URL"])
        if url.get_backend_name() != "postgresql" or not (url.database or "").endswith(
            "_test"
        ):
            self.fail("TEST_DATABASE_URL must target a PostgreSQL database ending in _test")
        self.raw = create_engine(url)
        self.addCleanup(self.raw.dispose)
        self.schema = "rules_" + uuid4().hex
        with self.raw.begin() as connection:
            connection.execute(CreateSchema(self.schema))
        self.addCleanup(self.drop_schema)
        self.engine = self.raw.execution_options(schema_translate_map={None: self.schema})
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine)

    def drop_schema(self):
        with self.raw.begin() as connection:
            connection.execute(DropSchema(self.schema, cascade=True))

    def assertRejected(self, db, pgcode):
        with self.assertRaises(IntegrityError) as caught:
            db.commit()
        db.rollback()
        self.assertEqual(caught.exception.orig.pgcode, pgcode)

    def test_names_are_unique_regardless_of_case(self):
        with self.Session() as db:
            db.add_all([m.Symptom(name="Fever"), m.TransmissionMethod(name="Contact")])
            db.commit()
            db.add(m.Symptom(name="fever"))
            self.assertRejected(db, UNIQUE_VIOLATION)
            db.add(m.TransmissionMethod(name="CONTACT"))
            self.assertRejected(db, UNIQUE_VIOLATION)

    def test_relationship_vocabulary_is_enforced(self):
        with self.Session() as db:
            disease = m.Disease(doid="DOID:990103", name="Vocabulary disease")
            indicator = m.WhoIndicator(indicator_code="TEST_VOCAB", indicator_name="Test")
            db.add_all([disease, indicator])
            db.flush()
            link = m.DiseaseIndicator(
                disease_id=disease.disease_id,
                indicator_id=indicator.indicator_id,
                relationship="mortality",
                relationship_type="disease_measure",
            )
            db.add(link)
            db.commit()
            link.relationship = "deaths"
            self.assertRejected(db, CHECK_VIOLATION)
            link.relationship_type = "other_measure"
            self.assertRejected(db, CHECK_VIOLATION)
            link.relationship, link.relationship_type = None, None  # NULL stays allowed
            db.commit()

    def test_disease_summary_view_counts_links_per_disease(self):
        with self.Session() as db:
            linked, empty = seed(db)
            rows = {row.disease_id: row for row in db.execute(select(m.disease_summary))}
        counts = lambda row: (  # noqa: E731
            row.symptom_count,
            row.transmission_count,
            row.indicator_count,
            row.mortality_indicator_count,
        )
        self.assertEqual(counts(rows[linked]), (2, 1, 2, 1))
        self.assertEqual(counts(rows[empty]), (0, 0, 0, 0))

    def test_setup_adds_missing_rules_and_skips_conflicting_data(self):
        with self.raw.begin() as connection:
            # Return to the shipped SQL export's state: no rules, plus a case conflict.
            connection.exec_driver_sql(f'SET LOCAL search_path TO "{self.schema}"')
            connection.exec_driver_sql("DROP VIEW disease_summary")
            connection.exec_driver_sql("DROP INDEX symptoms_name_lower_key")
            connection.exec_driver_sql("DROP INDEX transmission_methods_name_lower_key")
            for name, _, _ in setup_db.CHECKS:
                connection.exec_driver_sql(
                    f"ALTER TABLE disease_indicators DROP CONSTRAINT {name}"
                )
            connection.exec_driver_sql("INSERT INTO symptoms (name) VALUES ('Fever'), ('fever')")
        with self.raw.begin() as connection:
            connection.exec_driver_sql(f'SET LOCAL search_path TO "{self.schema}"')
            skipped = setup_db.apply_postgres_rules(connection)
            repeated = setup_db.apply_postgres_rules(connection)
            names = set(connection.exec_driver_sql("SELECT name FROM symptoms").scalars())
            indexes = set(
                connection.exec_driver_sql(
                    "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"
                ).scalars()
            )
            checks = set(
                connection.exec_driver_sql(
                    "SELECT conname FROM pg_constraint WHERE contype = 'c' "
                    "AND connamespace = current_schema()::regnamespace"
                ).scalars()
            )
            view = connection.exec_driver_sql("SELECT to_regclass('disease_summary')").scalar()
        self.assertEqual(len(skipped), 1)
        self.assertIn("symptoms_name_lower_key", skipped[0])
        self.assertIn("Fever", skipped[0])
        self.assertEqual(repeated, skipped)
        self.assertEqual(names, {"Fever", "fever"})  # nothing merged or deleted
        self.assertNotIn("symptoms_name_lower_key", indexes)
        self.assertIn("transmission_methods_name_lower_key", indexes)
        self.assertEqual(checks, {name for name, _, _ in setup_db.CHECKS})
        self.assertIsNotNone(view)


@unittest.skipUnless(os.getenv("TEST_MONGODB_URI"), "TEST_MONGODB_URI is not configured")
class MongoValidatorTests(unittest.TestCase):
    SNAPSHOT = {
        "doid": "DOID:10763",
        "disease_name": "hypertension",
        "indicator_code": "NCD_HYP_CONTROL_A",
        "indicator_name": "Hypertension effective treatment coverage (%)",
        "relationship": "treatment",
        "relationship_type": "supporting_measure",
        "location_type": "COUNTRY",
        "location": "PRY",
        "year": 2010,
        "value": 13.7,
        "low": 6.5,
        "high": 23.8,
        "comments": float("nan"),
        "data_source": float("nan"),
    }
    LIVE = {
        **SNAPSHOT,
        "value": None,
        "low": None,
        "high": None,
        "relationship": None,
        "source_provider": "WHO_GHO",
        "source_observation_id": "1797133",
        "who_Dim1": None,
        "who_Value": "Not applicable",
    }

    def setUp(self):
        from pymongo import MongoClient

        self.client = MongoClient(os.environ["TEST_MONGODB_URI"], serverSelectionTimeoutMS=5000)
        self.addCleanup(self.client.close)
        self.db = self.client["disease_wiki_test"]
        self.name = "rules_" + uuid4().hex
        self.addCleanup(self.db.drop_collection, self.name)

    def test_validator_accepts_both_document_shapes_and_rejects_bad_core_fields(self):
        from pymongo.errors import WriteError

        collection = self.db[self.name]
        collection.insert_one(dict(self.SNAPSHOT))
        self.assertIsNone(setup_db.apply_observation_validator(self.db, self.name))
        collection.insert_one(dict(self.LIVE))
        collection.insert_one(dict(self.SNAPSHOT, value=float("nan")))
        without_doid = {k: v for k, v in self.SNAPSHOT.items() if k != "doid"}
        bad = {
            "missing doid": without_doid,
            "malformed doid": dict(self.SNAPSHOT, doid="10763"),
            "year too early": dict(self.SNAPSHOT, year=1800),
            "fractional year": dict(self.SNAPSHOT, year=2010.5),
            "text value": dict(self.SNAPSHOT, value="13.7"),
            "empty location": dict(self.SNAPSHOT, location=""),
        }
        for label, document in bad.items():
            with self.subTest(label):
                with self.assertRaises(WriteError) as caught:
                    collection.insert_one(document)
                self.assertEqual(caught.exception.code, 121)  # DocumentValidationFailure
        with self.assertRaises(WriteError):
            collection.update_one({"source_provider": "WHO_GHO"}, {"$set": {"year": "2017"}})
        self.assertEqual(collection.count_documents({}), 3)

    def test_validator_is_not_added_over_invalid_documents(self):
        self.db[self.name].insert_one(dict(self.SNAPSHOT, year="2010"))
        reason = setup_db.apply_observation_validator(self.db, self.name)
        self.assertIn("1 existing document", reason)
        options = self.db.command("listCollections", filter={"name": self.name})
        self.assertNotIn("validator", options["cursor"]["firstBatch"][0]["options"])

    def test_missing_collection_is_reported_not_created(self):
        reason = setup_db.apply_observation_validator(self.db, self.name)
        self.assertIn("does not exist", reason)
        self.assertNotIn(self.name, self.db.list_collection_names())


if __name__ == "__main__":
    unittest.main()
