"""Add the small recovery tables to an existing database without changing its data.

Run once from the project root: python backend/setup_db.py
"""

from database.db import engine
from models.disease_model import DiseaseIndicatorExclusion, PendingDiseaseCleanup


def main():
    with engine.begin() as connection:
        for model in (DiseaseIndicatorExclusion, PendingDiseaseCleanup):
            model.__table__.create(bind=connection, checkfirst=True)
    print("Recovery tables ready. Existing disease and observation data was preserved.")


if __name__ == "__main__":
    main()
