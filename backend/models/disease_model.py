from sqlalchemy import (
    Boolean,
    Column,
    Integer,
    String,
    Text,
    ForeignKey,
    UniqueConstraint,
)
from database.db import Base


class Disease(Base):
    __tablename__ = "diseases"

    disease_id = Column(Integer, primary_key=True, autoincrement=True)
    doid = Column(String(50), unique=True, nullable=False)
    name = Column(String(255), nullable=False)


class DiseaseInformation(Base):
    __tablename__ = "disease_information"

    disease_id = Column(
        Integer, ForeignKey("diseases.disease_id", ondelete="CASCADE"), primary_key=True
    )
    definition = Column(Text)
    diagnosis = Column(Text)
    treatment = Column(Text)
    prevention = Column(Text)
    source = Column(String(100))
    source_url = Column(Text)
    cause = Column(Text)
    content_source = Column(String(50))
    cause_source = Column(String(50))
    diagnosis_source = Column(String(50))
    treatment_source = Column(String(50))
    prevention_source = Column(String(50))


class Symptom(Base):
    __tablename__ = "symptoms"

    symptom_id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), unique=True, nullable=False)


class DiseaseSymptom(Base):
    __tablename__ = "disease_symptoms"

    disease_id = Column(
        Integer, ForeignKey("diseases.disease_id", ondelete="CASCADE"), primary_key=True
    )
    symptom_id = Column(
        Integer, ForeignKey("symptoms.symptom_id", ondelete="CASCADE"), primary_key=True
    )


class TransmissionMethod(Base):
    __tablename__ = "transmission_methods"

    transmission_id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), unique=True, nullable=False)
    description = Column(Text)


class DiseaseTransmission(Base):
    __tablename__ = "disease_transmission"

    disease_id = Column(
        Integer, ForeignKey("diseases.disease_id", ondelete="CASCADE"), primary_key=True
    )
    transmission_id = Column(
        Integer,
        ForeignKey("transmission_methods.transmission_id", ondelete="CASCADE"),
        primary_key=True,
    )


class WhoIndicator(Base):
    __tablename__ = "who_indicators"

    indicator_id = Column(Integer, primary_key=True, autoincrement=True)
    indicator_code = Column(String(255), unique=True, nullable=False)
    indicator_name = Column(Text, nullable=False)


class DiseaseIndicator(Base):
    __tablename__ = "disease_indicators"

    disease_id = Column(
        Integer, ForeignKey("diseases.disease_id", ondelete="CASCADE"), primary_key=True
    )
    indicator_id = Column(
        Integer,
        ForeignKey("who_indicators.indicator_id", ondelete="CASCADE"),
        primary_key=True,
    )
    relationship = Column(String(100))
    relationship_type = Column(String(50))


class DiseaseIndicatorExclusion(Base):
    """Remember a local removal even when the original CSV still maps it."""

    __tablename__ = "disease_indicator_exclusions"

    disease_id = Column(
        Integer, ForeignKey("diseases.disease_id", ondelete="CASCADE"), primary_key=True
    )
    indicator_code = Column(String(255), primary_key=True)
    cleanup_pending = Column(Boolean, nullable=False, default=False)


class PendingDiseaseCleanup(Base):
    """Survive disease deletion so unfinished MongoDB cleanup can be retried."""

    __tablename__ = "pending_disease_cleanup"

    doid = Column(String(50), primary_key=True)
    deleted_disease_id = Column(Integer, nullable=False)  # Deliberately no FK.
    cleanup_pending = Column(Boolean, nullable=False, default=True)


class Location(Base):
    __tablename__ = "locations"

    location_id = Column(Integer, primary_key=True, autoincrement=True)
    location_code = Column(String(50), nullable=False)
    location_type = Column(String(50))

    # Adds the specific unique constraint for location_code + location_type
    __table_args__ = (
        UniqueConstraint("location_code", "location_type", name="unique_location"),
    )
