from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    ForeignKey,
    UniqueConstraint,
    event,
    func,
)
from database.db import Base

# Vocabulary of disease_indicators.relationship and relationship_type. The
# database enforces it with CHECK constraints; backend/setup_db.py adds the
# same constraints to existing databases.
RELATIONSHIPS = (
    "DALYs",
    "cases",
    "coverage",
    "diagnosis",
    "incidence",
    "mortality",
    "prevalence",
    "screening",
    "treatment",
    "vaccination coverage",
)
RELATIONSHIP_TYPES = ("disease_measure", "supporting_measure")


def allowed_values(column, values):
    listed = ", ".join(f"'{value}'" for value in values)
    return f"{column} IS NULL OR {column} IN ({listed})"


RELATIONSHIP_CHECK = allowed_values("relationship", RELATIONSHIPS)
RELATIONSHIP_TYPE_CHECK = allowed_values("relationship_type", RELATIONSHIP_TYPES)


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
    # "Fever" and "fever" are the same symptom.
    __table_args__ = (Index("symptoms_name_lower_key", func.lower(name), unique=True),)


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
    __table_args__ = (
        Index("transmission_methods_name_lower_key", func.lower(name), unique=True),
    )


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
    __table_args__ = (
        CheckConstraint(RELATIONSHIP_CHECK, name="disease_indicators_relationship_check"),
        CheckConstraint(
            RELATIONSHIP_TYPE_CHECK, name="disease_indicators_relationship_type_check"
        ),
    )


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


# disease_summary view: one row per disease with its link counts. Each count is
# aggregated in its own derived table before the LEFT JOIN, so joining several
# junction tables cannot multiply the rows and inflate the counts.
DISEASE_SUMMARY_SELECT = """
SELECT d.disease_id, d.doid, d.name,
       COALESCE(s.symptom_count, 0) AS symptom_count,
       COALESCE(t.transmission_count, 0) AS transmission_count,
       COALESCE(i.indicator_count, 0) AS indicator_count,
       COALESCE(i.mortality_indicator_count, 0) AS mortality_indicator_count
FROM {p}diseases d
LEFT JOIN (SELECT disease_id, count(*) AS symptom_count
           FROM {p}disease_symptoms GROUP BY disease_id) s
       ON s.disease_id = d.disease_id
LEFT JOIN (SELECT disease_id, count(*) AS transmission_count
           FROM {p}disease_transmission GROUP BY disease_id) t
       ON t.disease_id = d.disease_id
LEFT JOIN (SELECT disease_id, count(*) AS indicator_count,
                  sum(CASE WHEN relationship = 'mortality' THEN 1 ELSE 0 END)
                      AS mortality_indicator_count
           FROM {p}disease_indicators GROUP BY disease_id) i
       ON i.disease_id = d.disease_id
"""


def create_view_sql(dialect_name, prefix=""):
    """CREATE statement for disease_summary; prefix is an optional "schema." """
    if dialect_name == "postgresql":
        head = "CREATE OR REPLACE VIEW"
    elif dialect_name == "sqlite":
        head = "CREATE VIEW IF NOT EXISTS"
    else:
        head = "CREATE VIEW"
    return f"{head} {prefix}disease_summary AS{DISEASE_SUMMARY_SELECT.format(p=prefix)}"


# Read-only handle for queries. It lives in its own MetaData so that
# create_all() never tries to create it as a table.
disease_summary = Table(
    "disease_summary",
    MetaData(),
    Column("disease_id", Integer, primary_key=True),
    Column("doid", String(50)),
    Column("name", String(255)),
    Column("symptom_count", Integer),
    Column("transmission_count", Integer),
    Column("indicator_count", Integer),
    Column("mortality_indicator_count", Integer),
)


def _schema_prefix(connection):
    # Follow schema_translate_map, as the PostgreSQL integration tests use it.
    schema = (connection.get_execution_options().get("schema_translate_map") or {}).get(None)
    if not schema:
        return ""
    return connection.dialect.identifier_preparer.quote_schema(schema) + "."


@event.listens_for(Base.metadata, "after_create")
def _create_disease_summary(target, connection, **kw):
    connection.exec_driver_sql(
        create_view_sql(connection.dialect.name, _schema_prefix(connection))
    )


@event.listens_for(Base.metadata, "before_drop")
def _drop_disease_summary(target, connection, **kw):
    connection.exec_driver_sql(
        f"DROP VIEW IF EXISTS {_schema_prefix(connection)}disease_summary"
    )
