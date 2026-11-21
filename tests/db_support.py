"""Shared fixtures for the tests that use the real PostgreSQL and MongoDB servers.

No test touches the live data. PostgreSQL work happens in a temporary schema of
the database named by TEST_DATABASE_URL, whose name must end in _test, and
MongoDB work in a temporary collection of disease_wiki_test. Both are removed
when the test finishes. A test is skipped when its variable is unset, so the
suite still runs without the databases.

./run_tests.sh starts the databases and runs the suite inside the Compose
network, where both variables are set.

DiseaseFixture and ROW are the sample data that more than one test file uses.
"""

import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from uuid import uuid4

from pymongo import MongoClient
from pymongo.collection import Collection
from pymongo.errors import ConnectionFailure
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker
from sqlalchemy.schema import CreateSchema, DropSchema

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "backend"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from database.db import Base  # noqa: E402  (needs backend on sys.path)
from models import disease_model as m  # noqa: E402  (maps the tables and the view)

MONGO_DATABASE = "disease_wiki_test"

# One valid WHO observation, as the ETL prepares it for MongoDB.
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
OBSERVATIONS = [
    {"doid": "DOID:100", "value": 1},
    {"doid": "DOID:100", "value": 2},
    {"doid": "DOID:200", "value": 3},
]


def postgres_url():
    """The test database URL; skip the test when it is not configured."""
    value = os.getenv("TEST_DATABASE_URL")
    if not value:
        raise unittest.SkipTest("TEST_DATABASE_URL is not configured")
    url = make_url(value)
    if url.get_backend_name() != "postgresql" or not (url.database or "").endswith(
        "_test"
    ):
        raise AssertionError(
            "TEST_DATABASE_URL must target a PostgreSQL database ending in _test"
        )
    return url


def mongo_uri():
    """The test MongoDB URI; skip the test when it is not configured."""
    uri = os.getenv("TEST_MONGODB_URI")
    if not uri:
        raise unittest.SkipTest("TEST_MONGODB_URI is not configured")
    return uri


class MongoDriverSpy:
    """Watch the real MongoDB driver: record each call and fail it on request.

    calls[name] holds the first argument of every call to that collection
    method, or its keyword arguments when it takes none. Adding a name to
    `fail` makes the following calls raise ConnectionFailure instead of
    reaching the server, which is how the tests model an unavailable MongoDB;
    fail_from[name] = 2 fails only from the second call onwards. Reads through
    find() are never intercepted, so a test can still inspect its documents.
    """

    METHODS = ("bulk_write", "count_documents", "create_index", "delete_many")

    def __init__(self, test):
        self.calls = {name: [] for name in self.METHODS}
        self.fail = set()
        self.fail_from = {}
        for name in self.METHODS:
            patcher = patch.object(
                Collection, name, self._recorded(name, getattr(Collection, name))
            )
            patcher.start()
            test.addCleanup(patcher.stop)

    def _recorded(self, name, original):
        def method(collection, *arguments, **options):
            self.calls[name].append(arguments[0] if arguments else options)
            start = self.fail_from.get(name)
            if name in self.fail or (start and len(self.calls[name]) >= start):
                raise ConnectionFailure(f"Simulated {name} failure")
            return original(collection, *arguments, **options)

        return method


class DatabaseTestCase(unittest.TestCase):
    """Base class for tests on the real servers; setUp calls what it needs."""

    def use_postgres(self):
        """A temporary schema holding the application's tables and its view."""
        self.schema = "test_" + uuid4().hex
        # lock_timeout stops a blocked statement from hanging the suite, and
        # search_path lets the application's raw SQL and table inspections find
        # this schema just as they find the real one.
        self.raw = create_engine(
            postgres_url(),
            connect_args={
                "options": f"-c lock_timeout=10000 -c search_path={self.schema}"
            },
        )
        self.addCleanup(self.raw.dispose)
        with self.raw.begin() as connection:
            connection.execute(CreateSchema(self.schema))
        self.addCleanup(self.drop_schema)
        self.engine = self.raw.execution_options(
            schema_translate_map={None: self.schema}
        )
        Base.metadata.create_all(self.engine)
        self.Session = sessionmaker(bind=self.engine, autoflush=False)
        self.db = self.new_session()

    def new_session(self):
        """An extra session, closed before the temporary schema is dropped."""
        session = self.Session()
        self.addCleanup(session.close)
        return session

    def drop_schema(self):
        with self.raw.begin() as connection:
            connection.execute(DropSchema(self.schema, cascade=True))

    def use_mongo(self, documents=()):
        """A temporary collection that the application's own code connects to."""
        uri = mongo_uri()
        client = MongoClient(uri, serverSelectionTimeoutMS=5000)
        self.addCleanup(client.close)
        self.mongo_name = "test_" + uuid4().hex
        self.mongo_database = client[MONGO_DATABASE]
        self.addCleanup(self.mongo_database.drop_collection, self.mongo_name)
        self.collection = self.mongo_database[self.mongo_name]
        # database/observations.py reads these when the API opens a collection.
        settings = patch.dict(
            os.environ,
            {
                "MONGODB_URI": uri,
                "MONGODB_DATABASE": MONGO_DATABASE,
                "MONGODB_COLLECTION": self.mongo_name,
            },
        )
        settings.start()
        self.addCleanup(settings.stop)
        if documents:
            self.collection.insert_many([dict(document) for document in documents])
        self.spy = MongoDriverSpy(self)

    def documents(self, query=None):
        """Stored documents without their identifiers, for direct comparison."""
        return [
            {key: value for key, value in document.items() if key != "_id"}
            for document in self.collection.find(query or {})
        ]


class DiseaseFixture(DatabaseTestCase):
    """Two diseases with their links in PostgreSQL and observations in MongoDB.

    test_postgres_crud.py and test_consistency.py use it. A subclass can
    replace `observations` with the documents it needs.
    """

    observations = OBSERVATIONS

    def setUp(self):
        self.use_postgres()
        self.use_mongo(self.observations)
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

    def offline_mongo(self):
        """Make the first MongoDB call of a request fail, as an outage would."""
        self.spy.fail.add("count_documents")
