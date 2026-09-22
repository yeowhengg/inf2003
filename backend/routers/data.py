from fastapi import APIRouter, HTTPException
from schemas import disease_schema

router = APIRouter(
    prefix="/data",
    tags=["data"]
)

fake_db = []
current_id = 1

@router.post("/", response_model=disease_schema.ResponseMessage, status_code=201)
async def create_item(disease_data: disease_schema.InsertDisease):
    global current_id
    disease_assign_id = current_id
    
    new_data = {
        "disease_id": disease_assign_id,
        "disease_name": disease_data.disease_name,
        "disease_description": disease_data.disease_description
    }
    
    fake_db.append(new_data)
    current_id += 1
    
    return disease_schema.ResponseMessage(
        disease_id=disease_assign_id, 
        disease_name=disease_data.disease_name, 
        status_message="success"
    )

@router.get("/", response_model=list[disease_schema.GetDisease])
async def read_items():
    return fake_db