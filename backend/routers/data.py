"""Read-only endpoints for the Disease Wiki frontend."""
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from database.db import get_db
from database.observations import (get_coverage, get_metadata, get_observations, get_quality,
                                   get_statistics, get_trends)
from models import disease_model as m

router = APIRouter(prefix="/api/diseases", tags=["diseases"])

# Editorial picks drawn from the supplied SQL dataset, NOT a ranking of deaths.
# Mortality indicators in the source use incompatible units (counts, rates, %).
FEATURED = [
    "heart disease", "cerebrovascular disease", "diabetes mellitus",
    "tuberculosis", "malaria", "COVID-19", "breast cancer",
    "liver cancer", "meningitis", "cholera",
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
def featured_diseases(db: Session = Depends(get_db)):
    """Ten editorially selected examples, not a top-ten mortality ranking."""
    diseases = db.query(m.Disease).filter(m.Disease.name.in_(FEATURED)).all()
    by_name = {d.name.casefold(): d for d in diseases}
    ordered = [by_name[name.casefold()] for name in FEATURED if name.casefold() in by_name]
    if len(ordered) < 10:
        already = {d.disease_id for d in ordered}
        others = db.query(m.Disease).order_by(func.lower(m.Disease.name), m.Disease.disease_id).all()
        ordered += [d for d in others if d.disease_id not in already][:10-len(ordered)]
    ordered = ordered[:10]

    ids = [d.disease_id for d in ordered]
    infos = {i.disease_id: i for i in db.query(m.DiseaseInformation).filter(m.DiseaseInformation.disease_id.in_(ids)).all()} if ids else {}
    indicator_counts = dict(
        db.query(m.DiseaseIndicator.disease_id, func.count(m.DiseaseIndicator.indicator_id))
        .filter(m.DiseaseIndicator.disease_id.in_(ids), m.DiseaseIndicator.relationship == "mortality")
        .group_by(m.DiseaseIndicator.disease_id).all()
    ) if ids else {}

    return {
        "title": "10 featured diseases",
        "ranking": "editorial_selection",
        "note": "Chosen to illustrate this database. Not ranked by mortality: the available WHO indicators use differing units and periods.",
        "items": [_summary(d, infos.get(d.disease_id), indicator_counts.get(d.disease_id, 0)) for d in ordered],
    }


@router.get("/top-deadly", deprecated=True)
def legacy_top_deadly(db: Session = Depends(get_db)):
    """Legacy endpoint kept for the first frontend; no mortality claim."""
    d = db.query(m.Disease).filter(func.lower(m.Disease.name) == "tuberculosis").first()
    if d is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    info = db.get(m.DiseaseInformation, d.disease_id)
    return _summary(d, info)


@router.get("/filters")
def disease_filters(db: Session = Depends(get_db)):
    """Available first letters used by the A-Z navigation."""
    names = db.query(m.Disease.name).all()
    return {"letters": sorted({name[0][0].upper() for name in names if name[0]})}


@router.get("/search")
def search_diseases(q: str = Query(min_length=1, max_length=100), db: Session = Depends(get_db)):
    """Compatibility endpoint for the previous frontend."""
    term = f"%{_escape_like(q.strip())}%"
    items = (db.query(m.Disease)
             .filter(m.Disease.name.ilike(term, escape="\\"))
             .order_by(func.lower(m.Disease.name)).limit(10).all())
    return [{"disease_id": d.disease_id, "name": d.name} for d in items]


@router.get("")
def list_diseases(
    q: str = Query(default="", max_length=100),
    letter: str | None = Query(default=None, pattern=r"^[a-zA-Z]$"),
    mortality_only: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
):
    """Alphabetical paginated catalog with optional search and filters."""
    query = db.query(m.Disease)
    if q.strip():
        query = query.filter(m.Disease.name.ilike(f"%{_escape_like(q.strip())}%", escape="\\"))
    if letter:
        query = query.filter(m.Disease.name.ilike(f"{letter}%"))
    if mortality_only:
        has_mortality = (db.query(m.DiseaseIndicator)
                         .filter(m.DiseaseIndicator.disease_id == m.Disease.disease_id,
                                 m.DiseaseIndicator.relationship == "mortality")
                         .exists())
        query = query.filter(has_mortality)

    total = query.count()
    results = (query.order_by(func.lower(m.Disease.name), m.Disease.disease_id)
               .offset((page - 1) * page_size).limit(page_size).all())
    return {
        "items": [{"disease_id": d.disease_id, "doid": d.doid, "name": d.name} for d in results],
        "page": page, "page_size": page_size, "total": total,
        "pages": (total + page_size - 1) // page_size,
    }


@router.get("/coverage")
def disease_coverage(
    doid: list[str] = Query(default=[]),
    db: Session = Depends(get_db),
):
    """MongoDB summaries for at most 20 known diseases, used on the homepage."""
    if not doid or len(doid) > 20 or any(len(value) > 40 for value in doid):
        raise HTTPException(status_code=422, detail="Supply 1 to 20 DOIDs")
    existing = {row[0] for row in db.query(m.Disease.doid).filter(m.Disease.doid.in_(doid)).all()}
    return get_coverage(sorted(existing))


@router.get("/{disease_id}/metadata")
def disease_metadata(disease_id: int, db: Session = Depends(get_db)):
    """MongoDB aggregation: valid observations, years, indicators and places."""
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    return get_metadata(disease.doid)


@router.get("/{disease_id}/statistics")
def disease_statistics(
    disease_id: int,
    indicator_code: str | None = Query(default=None, max_length=100),
    location_type: str | None = Query(default=None, pattern="^(GLOBAL|REGION|COUNTRY)$"),
    location: str | None = Query(default=None, min_length=1, max_length=30),
    year: int | None = Query(default=None, ge=1900, le=2100),
    limit: int = Query(default=20, ge=1, le=50),
    db: Session = Depends(get_db),
):
    """Comparable source measurements; marks duplicated dimensions as ambiguous."""
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    return get_statistics(disease.doid, indicator_code=indicator_code,
                          location_type=location_type,
                          location=location.upper() if location else None,
                          year=year, limit=limit)


@router.get("/{disease_id}/trends")
def disease_trends(
    disease_id: int,
    indicator_code: str = Query(min_length=1, max_length=100),
    location_type: str = Query(default="GLOBAL", pattern="^(GLOBAL|REGION|COUNTRY)$"),
    location: str = Query(default="GLOBAL", min_length=1, max_length=30),
    year_from: int | None = Query(default=None, ge=1900, le=2100),
    year_to: int | None = Query(default=None, ge=1900, le=2100),
    db: Session = Depends(get_db),
):
    if year_from is not None and year_to is not None and year_from > year_to:
        raise HTTPException(status_code=422, detail="year_from must not exceed year_to")
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    return get_trends(disease.doid, indicator_code=indicator_code,
                      location_type=location_type, location=location.upper(),
                      year_from=year_from, year_to=year_to)


@router.get("/{disease_id}/quality")
def disease_quality(disease_id: int, db: Session = Depends(get_db)):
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
    db: Session = Depends(get_db),
):
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")
    return get_observations(disease.doid, indicator_code=indicator_code,
                            location=location, year=year, limit=limit)


@router.get("/{disease_id}")
def disease_details(disease_id: int, db: Session = Depends(get_db)):
    disease = db.get(m.Disease, disease_id)
    if disease is None:
        raise HTTPException(status_code=404, detail="Disease not found")

    info = db.get(m.DiseaseInformation, disease_id)
    symptoms = (db.query(m.Symptom.name)
                .join(m.DiseaseSymptom, m.Symptom.symptom_id == m.DiseaseSymptom.symptom_id)
                .filter(m.DiseaseSymptom.disease_id == disease_id)
                .order_by(m.Symptom.name).all())
    treatments = (db.query(m.Treatment.name)
                  .join(m.DiseaseTreatment, m.Treatment.treatment_id == m.DiseaseTreatment.treatment_id)
                  .filter(m.DiseaseTreatment.disease_id == disease_id)
                  .order_by(m.Treatment.name).all())
    transmissions = (db.query(m.TransmissionMethod.name, m.TransmissionMethod.description)
                     .join(m.DiseaseTransmission,
                           m.TransmissionMethod.transmission_id == m.DiseaseTransmission.transmission_id)
                     .filter(m.DiseaseTransmission.disease_id == disease_id)
                     .order_by(m.TransmissionMethod.name).all())
    indicators = (db.query(m.WhoIndicator.indicator_code,
                           m.WhoIndicator.indicator_name,
                           m.DiseaseIndicator.relationship)
                  .join(m.DiseaseIndicator, m.WhoIndicator.indicator_id == m.DiseaseIndicator.indicator_id)
                  .filter(m.DiseaseIndicator.disease_id == disease_id)
                  .order_by(m.WhoIndicator.indicator_name).all())

    return {
        "disease_id": disease.disease_id,
        "name": disease.name,
        "doid": disease.doid,
        "information": {
            "definition": info.definition if info else None,
            "diagnosis": info.diagnosis if info else None,
            "treatment": info.treatment if info else None,
            "prevention": info.prevention if info else None,
            "cause": info.cause if info else None,
            "source": info.source if info else None,
            "source_url": info.source_url if info else None,
        },
        "symptoms": [s.name for s in symptoms],
        "treatments": [t.name for t in treatments],
        "transmission": [{"name": t.name, "description": t.description} for t in transmissions],
        "indicators": [{"indicator_code": i.indicator_code,
                        "indicator_name": i.indicator_name,
                        "relationship": i.relationship} for i in indicators],
    }
