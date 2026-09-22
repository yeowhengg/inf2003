from pydantic import BaseModel
from typing import Union

class DiseaseBase(BaseModel):
    disease_name: str
    disease_description: str

class GetDisease(DiseaseBase): 
    disease_id: int
    
class InsertDisease(DiseaseBase):
    pass

class UpdateDisease(BaseModel):
    disease_id: int
    new_information: Union[str, dict] 

class ResponseMessage(BaseModel):
    disease_id: int
    disease_name: str
    status_message: str

class DiseaseResponse(DiseaseBase):
    disease_id: int
    
    class Config:
        from_attributes = True # Allows Pydantic to read SQLAlchemy ORM objects

