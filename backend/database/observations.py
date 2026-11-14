"""MongoDB query service for Disease Wiki (WHO observations import).

Each statistic is scoped to a disease, indicator, place and year. Repeated
measurement keys are flagged instead of silently picked or averaged.
"""

from contextlib import contextmanager
import math
import os

from fastapi import HTTPException

# BSON NaN sorts before ordinary nonnegative numbers. +Infinity is rejected
# by the strict finite upper bound. Negative and missing values are excluded.
VALID_VALUE = {"$type": "number", "$gte": 0, "$lte": 1e300}
OFFLINE = "MongoDB is not configured. Set MONGODB_URI and import the WHO observations."


@contextmanager
def _collection():
    # Local MongoDB is the default: one command starts FastAPI once the database is running.
    # An explicitly empty MONGODB_URI disables MongoDB (e.g. during offline development).
    uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
    if not uri:
        yield None
        return
    try:
        from pymongo import MongoClient
        from pymongo.errors import PyMongoError
        from pymongo.write_concern import WriteConcern
    except ImportError as exc:
        raise HTTPException(
            503, "PyMongo is missing. Install backend/requirements.txt."
        ) from exc
    try:
        with MongoClient(
            uri, serverSelectionTimeoutMS=2500, connectTimeoutMS=2500, timeoutMS=10000
        ) as client:
            collection = client[os.getenv("MONGODB_DATABASE", "disease_wiki")][
                os.getenv("MONGODB_COLLECTION", "observations")
            ]
            yield collection.with_options(
                write_concern=WriteConcern(w="majority", j=True)
            )
    except PyMongoError as exc:
        raise HTTPException(503, "WHO observations database is unavailable") from exc


def _valid(doid, **kwargs):
    return {
        "doid": doid,
        "value": VALID_VALUE,
        **{k: v for k, v in kwargs.items() if v is not None},
    }


def _source_match(col, doids):
    """Prefer a live WHO indicator over its dimension-poor legacy snapshot.

    Preserve legacy documents for recovery, but do not count them together with
    newly downloaded rows for the same disease and indicator.
    """
    doids = [doids] if isinstance(doids, str) else doids
    query = {"doid": {"$in": doids}}
    pairs = list(
        col.aggregate(
            [
                {"$match": {**query, "source_provider": "WHO_GHO"}},
                {
                    "$group": {
                        "_id": {"doid": "$doid", "indicator_code": "$indicator_code"}
                    }
                },
            ]
        )
    )
    if pairs:
        query["$or"] = [
            {"source_provider": "WHO_GHO"},
            {"$nor": [row["_id"] for row in pairs]},
        ]
    return query


def _clean(value):
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {k: _clean(v) for k, v in value.items() if k != "_id"}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


def get_coverage(doids: list[str]) -> dict:
    """Batch homepage metadata; one aggregation for the ten featured diseases."""
    with _collection() as col:
        if col is None:
            return {"available": False, "message": OFFLINE, "items": {}}
        rows = list(
            col.aggregate(
                [
                    {"$match": {**_source_match(col, doids), "value": VALID_VALUE}},
                    {
                        "$group": {
                            "_id": "$doid",
                            "observations": {"$sum": 1},
                            "first_year": {"$min": "$year"},
                            "last_year": {"$max": "$year"},
                            "countries": {
                                "$addToSet": {
                                    "$cond": [
                                        {"$eq": ["$location_type", "COUNTRY"]},
                                        "$location",
                                        None,
                                    ]
                                }
                            },
                        }
                    },
                ],
                allowDiskUse=True,
            )
        )
    return {
        "available": True,
        "items": {
            row["_id"]: {
                "valid_observation_count": row["observations"],
                "country_count": len(
                    [x for x in row["countries"] if isinstance(x, str)]
                ),
                "first_year": row["first_year"],
                "last_year": row["last_year"],
            }
            for row in rows
            if isinstance(row.get("_id"), str)
        },
    }


def get_metadata(doid: str) -> dict:
    """Count source records; aggregate coverage only from usable measurements."""
    with _collection() as col:
        if col is None:
            return {"available": False, "message": OFFLINE, "has_data": False}
        query = _source_match(col, doid)
        raw_count = col.count_documents(query)
        rows = list(
            col.aggregate(
                [
                    {"$match": {**query, "value": VALID_VALUE}},
                    {
                        "$group": {
                            "_id": "$doid",
                            "valid_count": {"$sum": 1},
                            "first_year": {"$min": "$year"},
                            "last_year": {"$max": "$year"},
                            "indicators": {
                                "$addToSet": {
                                    "code": "$indicator_code",
                                    "name": "$indicator_name",
                                    "relationship": "$relationship",
                                }
                            },
                            "locations": {
                                "$addToSet": {
                                    "type": "$location_type",
                                    "code": "$location",
                                }
                            },
                        }
                    },
                ],
                allowDiskUse=True,
            )
        )
    if not rows:
        return {
            "available": True,
            "has_data": False,
            "observation_count": raw_count,
            "valid_observation_count": 0,
            "excluded_observation_count": raw_count,
            "first_year": None,
            "last_year": None,
            "country_count": 0,
            "indicator_count": 0,
            "indicators": [],
            "locations": {},
        }
    row = rows[0]
    places = {}
    for location in row.get("locations", []):
        kind, code = location.get("type"), location.get("code")
        if isinstance(kind, str) and isinstance(code, str) and kind and code:
            places.setdefault(kind, set()).add(code)
    places = {kind: sorted(values) for kind, values in sorted(places.items())}
    inds = sorted(
        row.get("indicators", []),
        key=lambda x: (x.get("name") or "", x.get("code") or ""),
    )
    count = row["valid_count"]
    return {
        "available": True,
        "has_data": True,
        "observation_count": raw_count,
        "valid_observation_count": count,
        "excluded_observation_count": max(0, raw_count - count),
        "first_year": row["first_year"],
        "last_year": row["last_year"],
        "country_count": len(places.get("COUNTRY", [])),
        "indicator_count": len(inds),
        "indicators": inds,
        "locations": places,
        "message": "Observation counts describe data coverage, not the number of patients or deaths.",
    }


def _measurement_pipeline(match, *, ascending=False, limit=None):
    """One output for each unique indicator/location/year measurement key."""
    pipeline = [
        {"$match": match},
        {"$sort": {"year": 1 if ascending else -1, "_id": 1}},
        {
            "$group": {
                "_id": {
                    "indicator_code": "$indicator_code",
                    "location_type": "$location_type",
                    "location": "$location",
                    "year": "$year",
                },
                "indicator_name": {"$first": "$indicator_name"},
                "record_count": {"$sum": 1},
                "raw_value": {"$first": "$value"},
                "raw_low": {"$first": "$low"},
                "raw_high": {"$first": "$high"},
            }
        },
        {
            "$sort": {
                "_id.year": 1 if ascending else -1,
                "_id.indicator_code": 1,
                "_id.location_type": 1,
                "_id.location": 1,
            }
        },
    ]
    if limit is not None:
        pipeline.append({"$limit": limit})
    pipeline.append(
        {
            "$project": {
                "_id": 0,
                "indicator_code": "$_id.indicator_code",
                "indicator_name": 1,
                "location_type": "$_id.location_type",
                "location": "$_id.location",
                "year": "$_id.year",
                "record_count": 1,
                "ambiguous": {"$gt": ["$record_count", 1]},
                "value": {"$cond": [{"$eq": ["$record_count", 1]}, "$raw_value", None]},
                "low": {"$cond": [{"$eq": ["$record_count", 1]}, "$raw_low", None]},
                "high": {"$cond": [{"$eq": ["$record_count", 1]}, "$raw_high", None]},
            }
        }
    )
    return pipeline


def get_statistics(
    doid: str,
    *,
    indicator_code=None,
    location_type=None,
    location=None,
    year=None,
    limit=20
) -> dict:
    with _collection() as col:
        if col is None:
            return {"available": False, "message": OFFLINE, "items": []}
        query = {
            **_valid(
                doid,
                indicator_code=indicator_code,
                location_type=location_type,
                location=location,
                year=year,
            ),
            **_source_match(col, doid),
        }
        rows = list(
            col.aggregate(_measurement_pipeline(query, limit=limit), allowDiskUse=True)
        )
    return {
        "available": True,
        "items": _clean(rows),
        "message": "Units and populations differ by indicator. Repeated measurement keys have no selected value.",
    }


def get_trends(
    doid: str,
    *,
    indicator_code: str,
    location_type: str,
    location: str,
    year_from=None,
    year_to=None
) -> dict:
    query = _valid(
        doid,
        indicator_code=indicator_code,
        location_type=location_type,
        location=location,
    )
    if year_from is not None or year_to is not None:
        query["year"] = {}
        if year_from is not None:
            query["year"]["$gte"] = year_from
        if year_to is not None:
            query["year"]["$lte"] = year_to
    with _collection() as col:
        if col is None:
            return {"available": False, "message": OFFLINE, "points": []}
        query.update(_source_match(col, doid))
        rows = list(
            col.aggregate(
                _measurement_pipeline(query, ascending=True), allowDiskUse=True
            )
        )
    return {
        "available": True,
        "indicator_code": indicator_code,
        "location_type": location_type,
        "location": location,
        "points": _clean(rows),
        "message": "Each point is a single measurement key; repeated keys are flagged rather than averaged.",
    }


def get_quality(doid: str) -> dict:
    """Count missing/invalid source data and repeated dimension keys."""
    with _collection() as col:
        if col is None:
            return {"available": False, "message": OFFLINE}
        query = _source_match(col, doid)
        total = col.count_documents(query)
        valid = col.count_documents({**query, "value": VALID_VALUE})
        result = list(
            col.aggregate(
                [
                    {"$match": query},
                    {
                        "$group": {
                            "_id": {
                                "indicator_code": "$indicator_code",
                                "location_type": "$location_type",
                                "location": "$location",
                                "year": "$year",
                            },
                            "count": {"$sum": 1},
                        }
                    },
                    {"$match": {"count": {"$gt": 1}}},
                    {
                        "$group": {
                            "_id": None,
                            "duplicate_groups": {"$sum": 1},
                            "documents_in_duplicate_groups": {"$sum": "$count"},
                        }
                    },
                ],
                allowDiskUse=True,
            )
        )
    duplicates = result[0] if result else {}
    return {
        "available": True,
        "observation_count": total,
        "valid_observation_count": valid,
        "excluded_observation_count": max(0, total - valid),
        "duplicate_groups": duplicates.get("duplicate_groups", 0),
        "documents_in_duplicate_groups": duplicates.get(
            "documents_in_duplicate_groups", 0
        ),
        "message": "Repeated keys require investigation; they are not necessarily exact duplicates.",
    }


def get_observations(
    doid: str, *, indicator_code=None, location=None, year=None, limit=20
) -> dict:
    with _collection() as col:
        if col is None:
            return {"available": False, "message": OFFLINE, "items": []}
        query = {
            **_valid(doid, indicator_code=indicator_code, location=location, year=year),
            **_source_match(col, doid),
        }
        rows = list(
            col.find(query, {"_id": 0})
            .sort([("year", -1), ("indicator_code", 1), ("location", 1)])
            .limit(limit)
        )
    return {
        "available": True,
        "items": _clean(rows),
        "message": "Unaggregated source WHO observations; repeated keys may be present.",
    }
