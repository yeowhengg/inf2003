from pydantic import BaseModel
from typing import Optional, Union


#TODO: Add a new schema for the all tables in db. This will be used to validate incoming data and format outgoing data.

# 1. Base model matches the actual columns in the 'diseases' table
class DiseaseBase(BaseModel):
    doid: str
    name: str

# 2. Used for POST requests (creating a new disease)
class InsertDisease(DiseaseBase):
    pass

# 3. Used for PUT/PATCH requests (updating)
class UpdateDisease(BaseModel):
    disease_id: int
    # We make these Optional so the user can update just one field if they want
    doid: Optional[str] = None
    name: Optional[str] = None

# 4. Standard response for success messages
class ResponseMessage(BaseModel):
    disease_id: int
    name: str
    status_message: str

# 5. Used for GET requests (returning data to the user)
class DiseaseResponse(DiseaseBase):
    disease_id: int
    
    class Config:
        from_attributes = True # Allows Pydantic to read SQLAlchemy ORM objects
