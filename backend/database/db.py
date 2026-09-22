from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

# a pre prepared database engine file so that it is easier for us to integrate when saran is ready

#postgresql://user:password@host:port/database_name
SQLALCHEMY_DATABASE_URL = "postgresql://user:password@host:port/database_name"

engine = create_engine(SQLALCHEMY_DATABASE_URL)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()