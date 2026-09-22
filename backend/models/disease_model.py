from sqlalchemy import Column, Integer, String
from database.db import Base

# for now, we have no engine set up yet. so we will not be using this models file
class DiseaseDB(Base):
    __tablename__ = "diseases"

    disease_id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    disease_name = Column(String, unique=True, index=True)
    disease_description = Column(String)