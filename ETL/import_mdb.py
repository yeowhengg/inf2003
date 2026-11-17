"""Add prepared WHO observations without clearing the MongoDB collection."""

from hashlib import sha256
import json
import math
import os
from pathlib import Path

import pandas as pd

INPUT_FILE = Path(__file__).resolve().parents[1] / "data" / "mongodb_observations.csv"
REQUIRED = {
    "doid",
    "indicator_code",
    "indicator_name",
    "location_type",
    "location",
    "year",
    "value",
}
DISPLAY_FIELDS = {
    "_id",
    "disease_name",
    "indicator_name",
    "relationship",
    "relationship_type",
}


def prepare_records(frame):
    """Validate all rows before the first database write."""
    missing = REQUIRED - set(frame.columns)
    if missing:
        raise ValueError("Missing observation columns: " + ", ".join(sorted(missing)))
    if frame.empty:
        raise ValueError("No observations were supplied.")
    records = []
    for row in frame.to_dict("records"):
        record = {
            key: (
                None
                if pd.isna(value)
                or (isinstance(value, float) and not math.isfinite(value))
                else value
            )
            for key, value in row.items()
            if key != "_id"
        }
        for field in (
            "doid",
            "indicator_code",
            "indicator_name",
            "location_type",
            "location",
        ):
            if not isinstance(record[field], str) or not record[field].strip():
                raise ValueError(f"Observation {field} must be a non-empty string.")
        try:
            year = float(record["year"])
            if (
                not math.isfinite(year)
                or not year.is_integer()
                or not 1900 <= year <= 2100
            ):
                raise ValueError
            record["year"] = int(year)
            for field in ("value", "low", "high"):
                if record.get(field) is not None:
                    number = float(record[field])
                    record[field] = number if math.isfinite(number) else None
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(
                "Observations require an integer year (1900–2100) and numeric measurements."
            ) from exc
        records.append(record)
    return records


def import_observations(frame, collection):
    # Imported here: the backend loads this module at startup, and PyMongo is
    # optional while MONGODB_URI is empty.
    from pymongo import UpdateOne
    from pymongo.write_concern import WriteConcern

    records = prepare_records(frame)
    operations = []
    for record in records:
        if record.get("source_provider") == "WHO_GHO":
            # WHO's source ID identifies a measurement even when its value or
            # confidence interval is revised. Refresh it instead of appending.
            source_id = record.get("source_observation_id")
            if not isinstance(source_id, str) or not source_id:
                raise ValueError(
                    "Downloaded WHO observations need a source observation ID."
                )
            identity = [record["doid"], record["indicator_code"], source_id]
            record["_id"] = "who:" + sha256(json.dumps(identity).encode()).hexdigest()
            operations.append(
                UpdateOne(
                    {"_id": record["_id"]},
                    {
                        "$set": {
                            key: value for key, value in record.items() if key != "_id"
                        }
                    },
                    upsert=True,
                )
            )
            continue
        # Include every source dimension, not just disease/place/year. Names and
        # relationship labels may change without creating a new measurement.
        identity = {
            key: value for key, value in record.items() if key not in DISPLAY_FIELDS
        }
        digest = sha256(
            json.dumps(identity, sort_keys=True, allow_nan=False).encode()
        ).hexdigest()
        record["_id"] = "etl:" + digest
        # Older exports use ObjectIds and BSON NaN. Match their full content too;
        # null also matches a missing field, while NaN matches its legacy value.
        legacy = {
            key: {"$in": [None, float("nan")]} if value is None else value
            for key, value in identity.items()
        }
        operations.append(
            UpdateOne(
                {"$or": [{"_id": record["_id"]}, legacy]},
                {"$setOnInsert": record},
                upsert=True,
            )
        )
    # A successful result must include durable acknowledgement, even if the URI uses w=0.
    collection = collection.with_options(
        write_concern=WriteConcern(w="majority", j=True)
    )
    collection.create_index(
        [
            ("doid", 1),
            ("indicator_code", 1),
            ("location_type", 1),
            ("location", 1),
            ("year", 1),
        ],
        name="disease_indicator_location_year",
    )
    if any(record.get("source_provider") == "WHO_GHO" for record in records):
        collection.create_index(
            [("source_provider", 1), ("doid", 1), ("indicator_code", 1)],
            name="who_source_disease_indicator",
        )
    inserted, updated = 0, 0
    for start in range(0, len(operations), 1000):
        result = collection.bulk_write(operations[start : start + 1000], ordered=False)
        inserted += result.upserted_count
        if isinstance(getattr(result, "modified_count", None), int):
            updated += result.modified_count
    return {
        "processed": len(records),
        "inserted": inserted,
        "existing": len(records) - inserted,
        "updated": updated,
    }


def main():
    from pymongo import MongoClient

    frame = pd.read_csv(
        INPUT_FILE,
        dtype={
            field: str
            for field in (
                "doid",
                "indicator_code",
                "location",
                "value",
                "low",
                "high",
                "source_observation_id",
            )
        },
        low_memory=False,
    )
    uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
    if not uri:
        raise ValueError("MONGODB_URI is empty.")
    with MongoClient(uri, serverSelectionTimeoutMS=2500, timeoutMS=10000) as client:
        collection = client[os.getenv("MONGODB_DATABASE", "disease_wiki")][
            os.getenv("MONGODB_COLLECTION", "observations")
        ]
        print(import_observations(frame, collection))


if __name__ == "__main__":
    main()
