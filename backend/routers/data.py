from fastapi import APIRouter, HTTPException, Depends
from schemas import disease_schema
from database.db import get_db
import models.disease_model as db_models
import schemas
from sqlalchemy.orm import Session

router = APIRouter(
    prefix="/data",
    tags=["data"]
)

@router.get("/", response_model=list[disease_schema.DiseaseResponse])
async def get_diseases(skip: int = 0, limit: int = 10, db: Session = Depends(get_db)):
    return db.query(db_models.Disease).offset(skip).limit(limit).all()