"""Optional MongoDB access for imported WHO observations.

Read-only on purpose: the website presents a curated/imported dataset rather
than downloading medical data on each request. MongoDB is only queried when
MONGODB_URI is explicitly configured.
"""
import math
import os

from fastapi import HTTPException


def get_observations(doid: str, *, indicator_code: str | None = None,
                     location: str | None = None, year: int | None = None,
                     limit: int = 20) -> dict:
    uri = os.getenv("MONGODB_URI")
    if not uri:
        return {
            "available": False,
            "message": "WHO observations are not connected. Configure MONGODB_URI to enable them.",
            "items": [],
        }

    try:
        from pymongo import MongoClient
        from pymongo.errors import PyMongoError
    except ImportError:
        return {"available": False, "message": "Install backend requirements for MongoDB support.", "items": []}

    query = {"doid": doid, "value": {"$type": "number", "$gte": 0}}
    if indicator_code:
        query["indicator_code"] = indicator_code
    if location:
        query["location"] = location.upper()
    if year is not None:
        query["year"] = year

    try:
        with MongoClient(uri, serverSelectionTimeoutMS=2500) as client:
            collection = client[
                os.getenv("MONGODB_DATABASE", "disease_wiki")
            ][os.getenv("MONGODB_COLLECTION", "observations")]
            # Only nonnegative numeric observations (not NaN). The imported WHO
            # JSON contains many missing measurements encoded as NaN.
            result = list(
                collection.find(query, {"_id": 0})
                .sort([("year", -1), ("indicator_code", 1), ("location", 1)])
                .limit(limit)
            )
    except PyMongoError as exc:
        raise HTTPException(status_code=503, detail="WHO observations database is unavailable") from exc

    def sanitize(value):
        # After mongoimport, Extended JSON NaNs may be present as float('nan').
        # JSON does not permit NaN or Infinity.
        if isinstance(value, float) and not math.isfinite(value):
            return None
        if isinstance(value, dict):
            return {k: sanitize(v) for k, v in value.items()}
        if isinstance(value, list):
            return [sanitize(v) for v in value]
        return value

    return {
        "available": True,
        "message": "Values are reported by the imported WHO dataset. Indicators can use different units and years.",
        "items": [sanitize(item) for item in result],
    }
