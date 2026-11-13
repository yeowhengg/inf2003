from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)
from typing import Annotated


class ImportDisease(BaseModel):
    doid: str = Field(pattern=r"^DOID:[0-9]{1,12}$")
    include_medline: bool = True


class ImportStatistics(BaseModel):
    # Selecting a candidate explicitly approves its association with this disease.
    indicator_code: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,254}$")


# TODO: Add a new schema for the all tables in db. This will be used to validate incoming data and format outgoing data.


# 1. Base model matches the actual columns in the 'diseases' table
class DiseaseBase(BaseModel):
    doid: str
    name: str


# 2. Used for POST requests (creating a new disease)
class InsertDisease(DiseaseBase):
    pass


# 3. Partial reference-page updates. DOID is the fixed cross-database identity.
ReferenceName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)
]


class UpdateDisease(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ReferenceName | None = None
    definition: str | None = Field(default=None, max_length=30000)
    cause: str | None = Field(default=None, max_length=30000)
    diagnosis: str | None = Field(default=None, max_length=30000)
    treatment: str | None = Field(default=None, max_length=30000)
    prevention: str | None = Field(default=None, max_length=30000)
    symptoms: list[ReferenceName] | None = Field(default=None, max_length=100)
    transmission: list[ReferenceName] | None = Field(default=None, max_length=100)

    @field_validator("name", "symptoms", "transmission")
    @classmethod
    def reject_null_identity_or_lists(cls, value):
        if value is None:
            raise ValueError(
                "Use a non-empty name, or an empty list to remove all links."
            )
        return value

    @field_validator("definition", "cause", "diagnosis", "treatment", "prevention")
    @classmethod
    def trim_reference_text(cls, value):
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def require_change(self):
        if not self.model_fields_set:
            raise ValueError("Supply at least one field to update.")
        return self


# 4. Standard response for success messages
class ResponseMessage(BaseModel):
    disease_id: int
    name: str
    status_message: str


# 5. Used for GET requests (returning data to the user)
class DiseaseResponse(DiseaseBase):
    disease_id: int

    class Config:
        from_attributes = True  # Allows Pydantic to read SQLAlchemy ORM objects
