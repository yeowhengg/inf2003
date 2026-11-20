"""Add the recovery tables and database rules to an existing installation.

Run from the project root: python backend/setup_db.py   (./start.sh runs it in Docker.)
It is safe to repeat and never modifies or deletes records. If existing data
breaks a rule, that rule is skipped and the conflicting values are printed.

PostgreSQL: the two recovery tables, case-insensitive unique symptom and
transmission names, CHECK constraints on the indicator relationship vocabulary,
and the disease_summary view.
MongoDB: a $jsonSchema validator on the observations collection.
"""

import os
import sys

from sqlalchemy import text

from database.db import engine
from models.disease_model import (
    RELATIONSHIP_CHECK,
    RELATIONSHIP_TYPE_CHECK,
    DiseaseIndicatorExclusion,
    PendingDiseaseCleanup,
    create_view_sql,
)

NUMBER = ["int", "long", "double", "decimal"]
# Mirrors ETL/import_mdb.prepare_records: the core fields are required and typed,
# while optional WHO fields (bounds, population dimensions, source IDs) stay free.
# NaN is a double, so the snapshot's missing values still pass.
OBSERVATION_VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "doid",
            "indicator_code",
            "indicator_name",
            "location_type",
            "location",
            "year",
            "value",
        ],
        "properties": {
            "doid": {"bsonType": "string", "pattern": "^DOID:[0-9]+$"},
            "indicator_code": {
                "bsonType": "string",
                "pattern": "^[A-Za-z][A-Za-z0-9_]*$",
            },
            "indicator_name": {"bsonType": "string", "minLength": 1},
            "location_type": {"bsonType": "string", "minLength": 1},
            "location": {"bsonType": "string", "minLength": 1},
            "year": {"bsonType": ["int", "long"], "minimum": 1900, "maximum": 2100},
            "value": {"bsonType": NUMBER + ["null"]},
            "low": {"bsonType": NUMBER + ["null"]},
            "high": {"bsonType": NUMBER + ["null"]},
        },
    }
}

NAME_INDEXES = (
    ("symptoms", "symptoms_name_lower_key"),
    ("transmission_methods", "transmission_methods_name_lower_key"),
)
CHECKS = (
    ("disease_indicators_relationship_check", "relationship", RELATIONSHIP_CHECK),
    (
        "disease_indicators_relationship_type_check",
        "relationship_type",
        RELATIONSHIP_TYPE_CHECK,
    ),
)


def apply_postgres_rules(connection):
    """Apply the PostgreSQL rules in the caller's transaction; return skipped rules."""
    skipped = []
    for model in (DiseaseIndicatorExclusion, PendingDiseaseCleanup):
        model.__table__.create(bind=connection, checkfirst=True)
    for table, index in NAME_INDEXES:
        duplicates = connection.exec_driver_sql(
            f"SELECT string_agg(name, ' / ') FROM {table} "
            "GROUP BY lower(name) HAVING count(*) > 1"
        ).scalars().all()
        if duplicates:
            skipped.append(
                f"{index}: {table} has names that differ only in capitalisation "
                f"({'; '.join(duplicates)}). Merge them, then run this again."
            )
            continue
        connection.exec_driver_sql(
            f"CREATE UNIQUE INDEX IF NOT EXISTS {index} ON {table} (lower(name))"
        )
    for name, column, condition in CHECKS:
        present = connection.execute(
            text(
                "SELECT 1 FROM pg_constraint WHERE conname = :name "
                "AND conrelid = to_regclass('disease_indicators')"
            ),
            {"name": name},
        ).first()
        if present:
            continue
        invalid = connection.exec_driver_sql(
            f"SELECT DISTINCT {column} FROM disease_indicators WHERE NOT ({condition})"
        ).scalars().all()
        if invalid:
            skipped.append(
                f"{name}: disease_indicators.{column} has values outside the "
                f"vocabulary: {', '.join(map(str, invalid))}."
            )
            continue
        connection.exec_driver_sql(
            f"ALTER TABLE disease_indicators ADD CONSTRAINT {name} CHECK ({condition})"
        )
    connection.exec_driver_sql(create_view_sql("postgresql"))
    return skipped


def apply_observation_validator(database, name):
    """Add the validator to an existing collection; return why it was skipped, or None."""
    if name not in database.list_collection_names():
        return (
            f"MongoDB collection {name} does not exist yet. "
            "Import the observations, then run this again."
        )
    invalid = database[name].count_documents({"$nor": [OBSERVATION_VALIDATOR]})
    if invalid:
        noun = "document" if invalid == 1 else "documents"
        return f"{invalid:,} existing {noun} in {name} break the validator, so it was not added."
    # strict: every insert and update is checked; error: invalid writes are rejected.
    database.command(
        "collMod",
        name,
        validator=OBSERVATION_VALIDATOR,
        validationLevel="strict",
        validationAction="error",
    )
    return None


def setup_postgres():
    with engine.begin() as connection:
        skipped = apply_postgres_rules(connection)
    print(
        "PostgreSQL: recovery tables, case-insensitive unique names, relationship "
        "CHECK constraints and the disease_summary view checked.",
        flush=True,
    )
    return skipped


def setup_mongo():
    uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
    if not uri:
        return ["MongoDB is disabled (MONGODB_URI is empty), so no validator was added."]
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    try:
        with MongoClient(uri, serverSelectionTimeoutMS=5000) as client:
            database = client[os.getenv("MONGODB_DATABASE", "disease_wiki")]
            name = os.getenv("MONGODB_COLLECTION", "observations")
            reason = apply_observation_validator(database, name)
    except PyMongoError as exc:
        return [f"MongoDB is unreachable, so no validator was added ({exc.__class__.__name__})."]
    if reason:
        return [reason]
    print(f"MongoDB: $jsonSchema validator on {name} checked.", flush=True)
    return []


def main():
    skipped = setup_postgres() + setup_mongo()
    for reason in skipped:
        print("Skipped:", reason, flush=True)
    print("No existing records were changed.", flush=True)
    return 1 if skipped else 0


if __name__ == "__main__":
    sys.exit(main())
