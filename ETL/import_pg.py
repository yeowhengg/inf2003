import pandas as pd
import psycopg2


 
# PostgreSQL configuration
 

DB_NAME = "disease_wiki"
DB_USER = "postgres"
DB_PASSWORD = "password"
DB_HOST = "localhost"
DB_PORT = "5432"



 
# CSV files
 

DISEASE_FILE = "selected_diseases.csv"
INDICATOR_FILE = "selected_disease_indicators.csv"


 
# Connect to PostgreSQL
 

conn = psycopg2.connect(
    dbname=DB_NAME,
    user=DB_USER,
    password=DB_PASSWORD,
    host=DB_HOST,
    port=DB_PORT
)

cursor = conn.cursor()

print("Connected to PostgreSQL")


 
# Load CSV files
 

diseases = pd.read_csv(DISEASE_FILE)

indicators = pd.read_csv(INDICATOR_FILE)

print(f"Loaded {len(diseases)} diseases")
print(f"Loaded {len(indicators)} disease-indicator candidates")


 
# Insert diseases
 

print("\nImporting diseases...")

for _, row in diseases.iterrows():

    cursor.execute(
        """
        INSERT INTO diseases (doid, name)
        VALUES (%s, %s)
        ON CONFLICT (doid)
        DO NOTHING;
        """,
        (
            row["doid"],
            row["disease_name"]
        )
    )

conn.commit()

print("Diseases imported")


 
# Insert WHO indicators
 

print("\nImporting WHO indicators...")

unique_indicators = (
    indicators[
        ["indicator_code", "indicator_name"]
    ]
    .drop_duplicates(
        subset=["indicator_code"]
    )
)

for _, row in unique_indicators.iterrows():

    cursor.execute(
        """
        INSERT INTO who_indicators
        (
            indicator_code,
            indicator_name
        )
        VALUES (%s, %s)
        ON CONFLICT (indicator_code)
        DO NOTHING;
        """,
        (
            row["indicator_code"],
            row["indicator_name"]
        )
    )

conn.commit()

print(
    f"{len(unique_indicators)} WHO indicators imported"
)


 
# Close connection
 

cursor.close()
conn.close()

print("\n================================")
print("POSTGRES IMPORT COMPLETE")
print("================================")