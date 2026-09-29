from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# a pre prepared database engine file so that it is easier for us to integrate when saran is ready

SQLALCHEMY_DATABASE_URL = "postgresql+psycopg2://2003:ilove2003@localhost:5432/disease_wiki"
engine = create_engine(SQLALCHEMY_DATABASE_URL)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()

def create_database_tables():
    import models
    Base.metadata.create_all(bind=engine)
    print("Tables created")

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()