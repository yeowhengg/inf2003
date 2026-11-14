"""SQLAlchemy connection shared by the API and ORM models."""

import os

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# This fallback keeps the team's original local development configuration working.
# Use DATABASE_URL from the environment for any shared or deployed installation.
SQLALCHEMY_DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg2://2003:ilove2003@localhost:5432/disease_wiki",
)
engine = create_engine(SQLALCHEMY_DATABASE_URL, pool_pre_ping=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()


def create_database_tables():
    # Import the mapped entities before creating tables. This is only needed
    # for fresh, empty databases; importing the supplied SQL already creates them.
    import models.disease_model  # noqa: F401

    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
