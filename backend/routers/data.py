"""Disease catalogue, reference imports, and statistics endpoints."""

import re

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, inspect, or_
from sqlalchemy.orm import Session
from sqlalchemy.exc import SQLAlchemyError

from database.db import get_db, get_read_db
from database.observations import (
    _collection,
    get_coverage,
    get_metadata,
    get_observations,
    get_quality,
    get_statistics,
    get_trends,
)
import pandas as pd
from ETL.prepare_mdb import load_mappings, NoWhoMapping
from ETL.download_who import download_observations, search_indicators, WhoSourceError
from ETL.import_mdb import import_observations, prepare_records
from models import disease_model as m
from schemas.disease_schema import ImportDisease, ImportStatistics, UpdateDisease
import import_disease as importer

router = APIRouter(prefix="/api/diseases", tags=["diseases"])


def _locked_disease(db, disease_id):
    """Serialize writes to a disease and refresh any previously loaded ORM state."""
    return (
        db.query(m.Disease)
        .filter_by(disease_id=disease_id)
        .populate_existing()
        .with_for_update()
        .first()
    )


@router.get("/pending-cleanup")
def pending_disease_cleanup(db: Session = Depends(get_read_db)):
    rows = (
        db.query(m.PendingDiseaseCleanup)
        .filter_by(cleanup_pending=True)
        .order_by(m.PendingDiseaseCleanup.doid)
        .all()
    )
    return {
        "items": [
            {"doid": row.doid, "disease_id": row.deleted_disease_id} for row in rows
        ]
    }


@router.get("/discover")
def discover_diseases(
    q: str = Query(min_length=2, max_length=100), db: Session = Depends(get_read_db)
):
    if len(q.strip()) < 2:
        raise HTTPException(422, "Enter at least two characters.")
    items = importer.search_diseases(q.strip())
    existing = {
        row.doid: row.disease_id
        for row in db.query(m.Disease)
        .filter(m.Disease.doid.in_([item["doid"] for item in items]))
        .all()
    }
    return {
        "items": [{**item, "disease_id": existing.get(item["doid"])} for item in items]
    }


@router.post("/import")
def import_disease(payload: ImportDisease, db: Session = Depends(get_db)):
    return importer.import_disease(db, payload.doid, payload.include_medline)


# Editorial picks drawn from the supplied SQL dataset, NOT a ranking of deaths.
# Mortality indicators in the source use incompatible units (counts, rates, %).
FEATURED = [
    "heart disease",
    "cerebrovascular disease",
    "diabetes mellitus",
    "tuberculosis",
    "malaria",
    "COVID-19",
    "breast cancer",
    "liver cancer",
    "meningitis",
    "cholera",
]


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _summary(disease, info=None, indicator_count=0):
    return {
        "disease_id": disease.disease_id,
        "doid": disease.doid,
        "name": disease.name,
        "definition": info.definition if info else None,
        "mortality_indicator_count": indicator_count,
    }


@router.get("/top")
def featured_diseases(db: Session = Depends(get_read_db)):
    """Ten editorially selected examples, not a top-ten mortality ranking."""
    diseases = db.query(m.Disease).filter(m.Disease.name.in_(FEATURED)).all()
    by_name = {d.name.casefold(): d for d in diseases}
    ordered = [
        by_name[name.casefold()] for name in FEATURED if name.casefold() in by_name
    ]
    if len(ordered) < 10:
        already = {d.disease_id for d in ordered}
        others = (
            db.query(m.Disease)
            .order_by(func.lower(m.Disease.name), m.Disease.disease_id)
            .all()
        )
        ordered += [d for d in others if d.disease_id not in already][
            : 10 - len(ordered)
        ]
    ordered = ordered[:10]

    ids = [d.disease_id for d in ordered]
    infos = (
        {
            i.disease_id: i
            for i in db.query(m.DiseaseInformation)
            .filter(m.DiseaseInformation.disease_id.in_(ids))
            .all()
        }
        if ids
        else {}
    )
    indicator_counts = (
        dict(
            db.query(
                m.DiseaseIndicator.disease_id,
                func.count(m.DiseaseIndicator.indicator_id),
            )
            .filter(
                m.DiseaseIndicator.disease_id.in_(ids),
                m.DiseaseIndicator.relationship == "mortality",
            )
            .group_by(m.DiseaseIndicator.disease_id)
            .all()
        )
        if ids
        else {}
    )

    return {
        "title": "10 featured diseases",
        "ranking": "editorial_selection",
        "note": "Chosen to illustrate this database. Not ranked by mortality: the available WHO indicators use differing units and periods.",
        "items": [
            _summary(d, infos.get(d.disease_id), indicator_counts.get(d.disease_id, 0))
            for d in ordered
        ],
    }


@router.get("/top-deadly", deprecated=True)
def legacy_top_deadly(db: Session = Depends(get_read_db)):
    """Legacy endpoint kept for the first frontend; no mortality claim."""
    d = db.query(m.Disease).filter(func.lower(m.Disease.name) == "tuberculosis").first()
    if d is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    info = db.get(m.DiseaseInformation, d.disease_id)
    return _summary(d, info)


@router.get("/filters")
def disease_filters(db: Session = Depends(get_read_db)):
    """Available first letters used by the A-Z navigation."""
    names = db.query(m.Disease.name).all()
    return {"letters": sorted({name[0][0].upper() for name in names if name[0]})}


@router.get("/search")
def search_diseases(
    q: str = Query(min_length=1, max_length=100), db: Session = Depends(get_read_db)
):
    """Compatibility endpoint for the previous frontend."""
    term = f"%{_escape_like(q.strip())}%"
    items = (
        db.query(m.Disease)
        .filter(m.Disease.name.ilike(term, escape="\\"))
        .order_by(func.lower(m.Disease.name))
        .limit(10)
        .all()
    )
    return [{"disease_id": d.disease_id, "name": d.name} for d in items]


@router.get("")
def list_diseases(
    q: str = Query(default="", max_length=100),
    letter: str | None = Query(default=None, pattern=r"^[a-zA-Z]$"),
    mortality_only: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_read_db),
):
    """Alphabetical paginated catalog with optional search and filters."""
    query = db.query(m.Disease)
    if q.strip():
        query = query.filter(
            m.Disease.name.ilike(f"%{_escape_like(q.strip())}%", escape="\\")
        )
    if letter:
        query = query.filter(m.Disease.name.ilike(f"{letter}%"))
    if mortality_only:
        has_mortality = (
            db.query(m.DiseaseIndicator)
            .filter(
                m.DiseaseIndicator.disease_id == m.Disease.disease_id,
                m.DiseaseIndicator.relationship == "mortality",
            )
            .exists()
        )
        query = query.filter(has_mortality)

    total = query.count()
    results = (
        query.order_by(func.lower(m.Disease.name), m.Disease.disease_id)
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "items": [
            {"disease_id": d.disease_id, "doid": d.doid, "name": d.name}
            for d in results
        ],
        "page": page,
        "page_size": page_size,
        "total": total,
        "pages": (total + page_size - 1) // page_size,
    }


@router.get("/coverage")
def disease_coverage(
    doid: list[str] = Query(default=[]),
    db: Session = Depends(get_read_db),
):
    """MongoDB summaries for at most 20 known diseases, used on the homepage."""
    if not doid or len(doid) > 20 or any(len(value) > 40 for value in doid):
        raise HTTPException(status_code=422, detail="Supply 1 to 20 DOIDs")
    existing = {
        row[0]
        for row in db.query(m.Disease.doid).filter(m.Disease.doid.in_(doid)).all()
    }
    return get_coverage(sorted(existing))


@router.get("/{disease_id}/metadata")
def disease_metadata(disease_id: int, db: Session = Depends(get_read_db)):
    """MongoDB aggregation: valid observations, years, indicators and places."""
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    return get_metadata(disease.doid)


@router.get("/{disease_id}/who-indicators")
def who_indicators(
    disease_id: int,
    q: str = Query(min_length=2, max_length=100),
    db: Session = Depends(get_read_db),
):
    """Search WHO's official catalogue; candidates need the user's review."""
    if db.get(m.Disease, disease_id) is None:
        raise HTTPException(404, "Disease not found")
    if len(q.strip()) < 2:
        raise HTTPException(422, "Enter at least two characters.")
    try:
        return search_indicators(q.strip())
    except WhoSourceError as exc:
        raise HTTPException(502, str(exc)) from exc


def _who_mappings(disease, db, payload):
    _ensure_indicator_exclusions(db)
    if payload is not None:
        removed = db.get(
            m.DiseaseIndicatorExclusion, (disease.disease_id, payload.indicator_code)
        )
        if removed is not None and removed.cleanup_pending:
            raise ValueError(
                "Finish this indicator's pending statistics cleanup before adding it again."
            )
        return pd.DataFrame(
            [
                {
                    "doid": disease.doid,
                    "disease_name": disease.name,
                    "indicator_code": payload.indicator_code,
                }
            ]
        )
    rows = (
        db.query(
            m.WhoIndicator.indicator_code,
            m.WhoIndicator.indicator_name,
            m.DiseaseIndicator.relationship,
            m.DiseaseIndicator.relationship_type,
        )
        .join(
            m.DiseaseIndicator,
            m.WhoIndicator.indicator_id == m.DiseaseIndicator.indicator_id,
        )
        .filter(m.DiseaseIndicator.disease_id == disease.disease_id)
        .all()
    )
    saved = [
        {
            "doid": disease.doid,
            "disease_name": disease.name,
            "indicator_code": row.indicator_code,
            "indicator_name": row.indicator_name,
            "relationship": row.relationship,
            "relationship_type": row.relationship_type,
        }
        for row in rows
    ]
    # Existing SQL mappings and explicitly selected indicators work without CSVs.
    try:
        reviewed = load_mappings(doid=disease.doid).to_dict("records")
    except (FileNotFoundError, NoWhoMapping):
        reviewed = []
    excluded = {
        row.indicator_code
        for row in db.query(m.DiseaseIndicatorExclusion)
        .filter_by(disease_id=disease.disease_id)
        .all()
    }
    mapping = pd.DataFrame(
        [row for row in saved + reviewed if row["indicator_code"] not in excluded]
    )
    if mapping.empty:
        raise ValueError(
            "No WHO indicator is linked to this disease yet. Use 'Find a WHO indicator', review a result, and select 'Download and import'."
        )
    return mapping.drop_duplicates(["doid", "indicator_code"], keep="first")


@router.post("/{disease_id}/import-statistics")
def import_statistics(
    disease_id: int,
    db: Session = Depends(get_db),
    payload: ImportStatistics | None = None,
):
    """Download official WHO observations, then save their SQL links and MongoDB data."""
    disease = _locked_disease(db, disease_id)
    if disease is None:
        raise HTTPException(404, "Disease not found")
    try:
        mapping = _who_mappings(disease, db, payload)
        frame = download_observations(mapping)
        frame["disease_name"] = disease.name
        records = prepare_records(frame)  # Validate all input before database writes.
    except WhoSourceError as exc:
        raise HTTPException(502, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc

    try:
        for row in (
            frame.drop_duplicates("indicator_code")
            .sort_values("indicator_code")
            .to_dict("records")
        ):
            indicator = (
                db.query(m.WhoIndicator)
                .filter_by(indicator_code=row["indicator_code"])
                .with_for_update()
                .first()
            )
            if indicator is None:
                indicator = m.WhoIndicator(
                    indicator_code=row["indicator_code"],
                    indicator_name=row["indicator_name"],
                )
                db.add(indicator)
                db.flush()
            identity = {
                "disease_id": disease_id,
                "indicator_id": indicator.indicator_id,
            }
            if db.query(m.DiseaseIndicator).filter_by(**identity).first() is None:
                db.add(
                    m.DiseaseIndicator(
                        **identity,
                        relationship=row.get("relationship"),
                        relationship_type=row.get("relationship_type"),
                    )
                )
            removed = db.get(
                m.DiseaseIndicatorExclusion, (disease_id, row["indicator_code"])
            )
            if removed is not None:
                db.delete(
                    removed
                )  # An explicit successful selection restores the link.
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            503,
            "WHO indicator mappings could not be saved. Check PostgreSQL and retry.",
        ) from exc

    # SQL commit released the first lock. Recheck and hold it during MongoDB writes
    # so a concurrent disease/indicator deletion cannot be followed by stale inserts.
    try:
        if _locked_disease(db, disease_id) is None:
            raise HTTPException(
                409, "The disease was deleted during import. Reload the page."
            )
        linked = {
            row[0]
            for row in db.query(m.WhoIndicator.indicator_code)
            .join(
                m.DiseaseIndicator,
                m.WhoIndicator.indicator_id == m.DiseaseIndicator.indicator_id,
            )
            .filter(m.DiseaseIndicator.disease_id == disease_id)
            .all()
        }
        if not set(frame.indicator_code).issubset(linked):
            raise HTTPException(
                409,
                "An indicator was removed during import. Reload the page and retry.",
            )
        with _collection() as collection:
            if collection is None:
                raise HTTPException(
                    503, "MongoDB is unavailable. Start it and retry the WHO import."
                )
            result = import_observations(frame, collection)
    finally:
        db.rollback()  # Release the read/row-lock transaction; SQL mappings are already committed.
    return {
        **result,
        "usable": sum(
            row["value"] is not None and 0 <= row["value"] <= 1e300 for row in records
        ),
        "indicators": int(frame.indicator_code.nunique()),
        **frame.attrs,
    }


@router.get("/{disease_id}/statistics")
def disease_statistics(
    disease_id: int,
    indicator_code: str | None = Query(default=None, max_length=100),
    location_type: str | None = Query(default=None, min_length=1, max_length=50),
    location: str | None = Query(default=None, min_length=1, max_length=30),
    year: int | None = Query(default=None, ge=1900, le=2100),
    limit: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_read_db),
):
    """Comparable source measurements; marks duplicated dimensions as ambiguous."""
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    return get_statistics(
        disease.doid,
        indicator_code=indicator_code,
        location_type=location_type,
        location=location,
        year=year,
        limit=limit,
    )


@router.get("/{disease_id}/trends")
def disease_trends(
    disease_id: int,
    indicator_code: str = Query(min_length=1, max_length=100),
    location_type: str = Query(default="GLOBAL", min_length=1, max_length=50),
    location: str = Query(default="GLOBAL", min_length=1, max_length=30),
    year_from: int | None = Query(default=None, ge=1900, le=2100),
    year_to: int | None = Query(default=None, ge=1900, le=2100),
    db: Session = Depends(get_read_db),
):
    if year_from is not None and year_to is not None and year_from > year_to:
        raise HTTPException(status_code=422, detail="year_from must not exceed year_to")
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    return get_trends(
        disease.doid,
        indicator_code=indicator_code,
        location_type=location_type,
        location=location,
        year_from=year_from,
        year_to=year_to,
    )


@router.get("/{disease_id}/quality")
def disease_quality(disease_id: int, db: Session = Depends(get_read_db)):
    """MongoDB aggregation: excluded values and potential duplicate groups."""
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    return get_quality(disease.doid)


@router.get("/{disease_id}/observations")
def disease_observations(
    disease_id: int,
    indicator_code: str | None = Query(default=None, max_length=100),
    location: str | None = Query(default=None, max_length=30),
    year: int | None = Query(default=None, ge=1900, le=2100),
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_read_db),
):
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    return get_observations(
        disease.doid,
        indicator_code=indicator_code,
        location=location,
        year=year,
        limit=limit,
    )


def _ensure_indicator_exclusions(db):
    """Add the feature table to existing installations without restoring a dump."""
    m.DiseaseIndicatorExclusion.__table__.create(bind=db.connection(), checkfirst=True)


@router.delete("/{disease_id}/indicators/{indicator_code}")
def delete_disease_indicator(
    disease_id: int, indicator_code: str, db: Session = Depends(get_db)
):
    """Remove one disease's indicator link and observations, with retryable cleanup."""
    disease = _locked_disease(db, disease_id)
    if disease is None:
        raise HTTPException(404, "Disease not found")
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,254}", indicator_code):
        raise HTTPException(422, "Enter a valid WHO indicator code.")
    _ensure_indicator_exclusions(db)
    indicator = (
        db.query(m.WhoIndicator)
        .filter_by(indicator_code=indicator_code)
        .with_for_update()
        .first()
    )
    link = (
        db.get(m.DiseaseIndicator, (disease_id, indicator.indicator_id))
        if indicator
        else None
    )
    removed = db.get(m.DiseaseIndicatorExclusion, (disease_id, indicator_code))
    if link is None and removed is None:
        raise HTTPException(404, "This WHO indicator is not linked to this disease.")
    if link is None and removed is not None and not removed.cleanup_pending:
        return {
            "indicator_code": indicator_code,
            "deleted": True,
            "cleanup_pending": False,
            "observations_deleted": 0,
            "message": "This WHO indicator has already been deleted from this disease.",
        }
    sql_deleted = link is None
    query = {"doid": disease.doid, "indicator_code": indicator_code}
    try:
        with _collection() as collection:
            if collection is None:
                raise HTTPException(
                    503, "Start MongoDB before deleting this WHO indicator."
                )
            collection.count_documents(query, limit=1)
            if link is not None:
                try:
                    db.delete(link)
                    if removed is None:
                        removed = m.DiseaseIndicatorExclusion(
                            disease_id=disease_id,
                            indicator_code=indicator_code,
                            cleanup_pending=True,
                        )
                        db.add(removed)
                    else:
                        removed.cleanup_pending = True
                    db.flush()
                    # A shared catalogue entry is deleted only after its final
                    # disease link is removed. Other diseases' observations survive.
                    if (
                        db.query(m.DiseaseIndicator)
                        .filter_by(indicator_id=indicator.indicator_id)
                        .first()
                        is None
                    ):
                        db.delete(indicator)
                    db.commit()
                    sql_deleted = True
                except SQLAlchemyError as exc:
                    db.rollback()
                    raise HTTPException(
                        503,
                        "The WHO indicator could not be deleted. No statistics were removed.",
                    ) from exc
            count = collection.delete_many(query).deleted_count
            try:
                removed.cleanup_pending = False
                db.commit()
            except SQLAlchemyError as exc:
                db.rollback()
                raise HTTPException(
                    503,
                    "Statistics were removed, but cleanup completion could not be recorded. Retry cleanup.",
                ) from exc
    except HTTPException:
        if not sql_deleted:
            raise
        return {
            "indicator_code": indicator_code,
            "deleted": True,
            "cleanup_pending": True,
            "observations_deleted": None,
            "message": "The indicator link was deleted, but statistics cleanup is pending. Retry cleanup.",
        }
    return {
        "indicator_code": indicator_code,
        "deleted": True,
        "cleanup_pending": False,
        "observations_deleted": count,
        "message": "The WHO indicator and its statistics were deleted from this disease.",
    }


def _replace_links(db, disease_id, names, entity, association, identity_field):
    """Replace this disease's links without changing shared reference records."""
    db.query(association).filter_by(disease_id=disease_id).delete(
        synchronize_session=False
    )
    unique = {name.casefold(): name for name in names}
    for name in unique.values():
        item = db.query(entity).filter(func.lower(entity.name) == name.lower()).first()
        if item is None:
            item = entity(name=name)
            db.add(item)
            db.flush()
        db.add(
            association(
                disease_id=disease_id, **{identity_field: getattr(item, identity_field)}
            )
        )


@router.patch("/{disease_id}")
def update_disease(
    disease_id: int, payload: UpdateDisease, db: Session = Depends(get_db)
):
    """Update local reference content while preserving the disease's DOID."""
    disease = _locked_disease(db, disease_id)
    if disease is None:
        raise HTTPException(404, "Disease not found")
    changes = payload.model_dump(exclude_unset=True)
    try:
        if "name" in changes:
            disease.name = changes["name"]
        text_fields = {"definition", "cause", "diagnosis", "treatment", "prevention"}
        if text_fields & changes.keys():
            info = db.get(m.DiseaseInformation, disease_id)
            if info is None:
                info = m.DiseaseInformation(disease_id=disease_id)
                db.add(info)
            for field in text_fields & changes.keys():
                if getattr(info, field) != changes[field]:
                    setattr(info, field, changes[field])
                    provenance = (
                        "content_source" if field == "definition" else field + "_source"
                    )
                    setattr(
                        info, provenance, "Edited locally" if changes[field] else None
                    )
        if "symptoms" in changes:
            _replace_links(
                db,
                disease_id,
                changes["symptoms"],
                m.Symptom,
                m.DiseaseSymptom,
                "symptom_id",
            )
        if "transmission" in changes:
            _replace_links(
                db,
                disease_id,
                changes["transmission"],
                m.TransmissionMethod,
                m.DiseaseTransmission,
                "transmission_id",
            )
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            503, "The changes could not be saved. Check PostgreSQL and retry."
        ) from exc
    return disease_details(disease_id, db)


@router.delete("/{disease_id}")
def delete_disease(
    disease_id: int,
    doid: str = Query(pattern=r"^DOID:[0-9]{1,12}$"),
    db: Session = Depends(get_db),
):
    """Delete a reference page and its observations; allow cleanup to be retried.

    The expected DOID guards against deleting the wrong page from stale UI state.
    A retry can clean orphaned observations only if no current SQL disease uses
    that DOID. Shared symptoms, transmission methods and WHO indicators survive.
    """
    disease = _locked_disease(db, disease_id)
    if disease is not None and disease.doid != doid:
        raise HTTPException(
            409,
            "The disease identifier does not match. Reload the page before deleting.",
        )
    if disease is None and db.query(m.Disease).filter_by(doid=doid).first() is not None:
        raise HTTPException(
            404, "Disease not found at this address. Reload the catalogue."
        )
    cleanup = (
        db.query(m.PendingDiseaseCleanup)
        .filter_by(doid=doid)
        .populate_existing()
        .with_for_update()
        .first()
    )
    if disease is None:
        if cleanup is None or cleanup.deleted_disease_id != disease_id:
            raise HTTPException(404, "Disease not found")
        if not cleanup.cleanup_pending:
            return {
                "disease_id": disease_id,
                "doid": doid,
                "deleted": True,
                "cleanup_pending": False,
                "observations_deleted": 0,
                "message": "The disease and its linked records have already been deleted.",
            }
    sql_deleted = disease is None
    try:
        with _collection() as collection:
            if collection is None:
                raise HTTPException(
                    503,
                    "Start MongoDB before deleting so this disease's statistics can also be removed.",
                )
            # Check MongoDB before removing the reference page. A later network
            # failure is still possible because the two DBs share no transaction.
            collection.count_documents({"doid": doid}, limit=1)
            if disease is not None:
                try:
                    if cleanup is None:
                        cleanup = m.PendingDiseaseCleanup(
                            doid=doid,
                            deleted_disease_id=disease_id,
                            cleanup_pending=True,
                        )
                        db.add(cleanup)
                    else:
                        cleanup.deleted_disease_id = disease_id
                        cleanup.cleanup_pending = True
                    db.delete(disease)
                    db.commit()  # Commit the recovery marker together with the SQL deletion.
                    sql_deleted = True
                except SQLAlchemyError as exc:
                    db.rollback()
                    raise HTTPException(
                        503,
                        "The disease could not be deleted from PostgreSQL. No statistics were removed.",
                    ) from exc
            cleanup = (
                db.query(m.PendingDiseaseCleanup)
                .filter_by(doid=doid)
                .populate_existing()
                .with_for_update()
                .first()
            )
            if cleanup is None or not cleanup.cleanup_pending:
                # Another cleanup finished while this request was between SQL transactions.
                # A subsequent reimport may already have consumed the completed marker.
                db.rollback()
                return {
                    "disease_id": disease_id,
                    "doid": doid,
                    "deleted": True,
                    "cleanup_pending": False,
                    "observations_deleted": 0,
                    "message": "This deletion has already completed. Reload the catalogue.",
                }
            count = collection.delete_many({"doid": doid}).deleted_count
            try:
                cleanup.cleanup_pending = False
                db.commit()
            except SQLAlchemyError as exc:
                db.rollback()
                raise HTTPException(
                    503,
                    "Statistics cleanup completion could not be saved. Retry cleanup.",
                ) from exc
    except HTTPException:
        db.rollback()
        if not sql_deleted:
            raise
        return {
            "disease_id": disease_id,
            "doid": doid,
            "deleted": True,
            "cleanup_pending": True,
            "observations_deleted": None,
            "message": "The disease page was deleted, but its statistics could not be removed. Retry statistics cleanup.",
        }
    return {
        "disease_id": disease_id,
        "doid": doid,
        "deleted": True,
        "cleanup_pending": False,
        "observations_deleted": count,
        "message": "The disease and its linked records were deleted.",
    }


@router.get("/{disease_id}")
def disease_details(disease_id: int, db: Session = Depends(get_read_db)):
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")

    pending = []
    if inspect(db.connection()).has_table(m.DiseaseIndicatorExclusion.__tablename__):
        pending = [
            row.indicator_code
            for row in db.query(m.DiseaseIndicatorExclusion)
            .filter_by(disease_id=disease_id, cleanup_pending=True)
            .order_by(m.DiseaseIndicatorExclusion.indicator_code)
            .all()
        ]

    info = db.get(m.DiseaseInformation, disease_id)
    symptoms = (
        db.query(m.Symptom.name)
        .join(m.DiseaseSymptom, m.Symptom.symptom_id == m.DiseaseSymptom.symptom_id)
        .filter(m.DiseaseSymptom.disease_id == disease_id)
        .order_by(m.Symptom.name)
        .all()
    )
    transmissions = (
        db.query(m.TransmissionMethod.name, m.TransmissionMethod.description)
        .join(
            m.DiseaseTransmission,
            m.TransmissionMethod.transmission_id
            == m.DiseaseTransmission.transmission_id,
        )
        .filter(m.DiseaseTransmission.disease_id == disease_id)
        .order_by(m.TransmissionMethod.name)
        .all()
    )
    indicators = (
        db.query(
            m.WhoIndicator.indicator_code,
            m.WhoIndicator.indicator_name,
            m.DiseaseIndicator.relationship,
        )
        .join(
            m.DiseaseIndicator,
            m.WhoIndicator.indicator_id == m.DiseaseIndicator.indicator_id,
        )
        .filter(m.DiseaseIndicator.disease_id == disease_id)
        .order_by(m.WhoIndicator.indicator_name)
        .all()
    )

    return {
        "disease_id": disease.disease_id,
        "name": disease.name,
        "doid": disease.doid,
        "pending_indicator_cleanup": pending,
        "information": {
            "definition": info.definition if info else None,
            "diagnosis": info.diagnosis if info else None,
            "treatment": info.treatment if info else None,
            "prevention": info.prevention if info else None,
            "cause": info.cause if info else None,
            "source": info.source if info else None,
            "source_url": info.source_url if info else None,
            "definition_source": info.content_source if info else None,
            "cause_source": info.cause_source if info else None,
            "diagnosis_source": info.diagnosis_source if info else None,
            "treatment_source": info.treatment_source if info else None,
            "prevention_source": info.prevention_source if info else None,
        },
        "symptoms": [s.name for s in symptoms],
        "transmission": [
            {"name": t.name, "description": t.description} for t in transmissions
        ],
        "indicators": [
            {
                "indicator_code": i.indicator_code,
                "indicator_name": i.indicator_name,
                "relationship": i.relationship,
            }
            for i in indicators
        ],
    }
