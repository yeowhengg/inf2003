from fastapi import APIRouter, HTTPException, Depends
from schemas import disease_schema
from database.db import get_db
import models.disease_model as db_models
import schemas
from sqlalchemy.orm import Session

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from database.db import get_db
import models.disease_model as db_models

router = APIRouter(
    prefix="/api/diseases",
    tags=["diseases"]
)

@router.get("/top-deadly")
def get_top_deadly(db: Session = Depends(get_db)):
    # Grabs Tuberculosis as the example top deadly disease
    disease = db.query(db_models.Disease).filter(db_models.Disease.name == "tuberculosis").first()
    info = db.query(db_models.DiseaseInformation).filter(db_models.DiseaseInformation.disease_id == disease.disease_id).first()
    
    return {
        "disease_id": disease.disease_id,
        "name": disease.name,
        "definition": info.definition if info else None
    }

@router.get("/search")
def search_diseases(q: str, db: Session = Depends(get_db)):
    search_term = f"%{q.lower()}%"
    diseases = db.query(db_models.Disease).filter(
        db_models.Disease.name.ilike(search_term)
    ).limit(10).all()
    
    return [{"disease_id": d.disease_id, "name": d.name} for d in diseases]

@router.get("/{disease_id}")
def get_disease_details(disease_id: int, db: Session = Depends(get_db)):
    disease = db.query(db_models.Disease).filter(db_models.Disease.disease_id == disease_id).first()
    info = db.query(db_models.DiseaseInformation).filter(db_models.DiseaseInformation.disease_id == disease_id).first()
    
    if not disease:
        return {"error": "Disease not found"}

    return {
        "disease_id": disease.disease_id,
        "name": disease.name,
        "doid": disease.doid,
        "information": {
            "definition": info.definition if info else None,
            "diagnosis": info.diagnosis if info else None,
            "treatment": info.treatment if info else None,
            "prevention": info.prevention if info else None
        }
    }