import pandas as pd
import psycopg2


CSV_FILE = "data/disease_ontology_metadata.csv"

DB_CONFIG = {
    "host": "localhost",
    "database": "disease_wiki",
    "user": "postgres",
    "password": "password",
    "port": 5432
}



 
# Load Disease Ontology data
 

df = pd.read_csv(CSV_FILE)

print("=" * 60)
print("DISEASE ONTOLOGY DEFINITION IMPORT")
print("=" * 60)

print(f"DO records: {len(df)}")
print(f"Definitions: {df['definition'].notna().sum()}")
print(f"Missing definitions: {df['definition'].isna().sum()}")


 
# Connect PostgreSQL
 

conn = psycopg2.connect(**DB_CONFIG)
cur = conn.cursor()


 
# Insert/update disease information
 

sql = """
INSERT INTO disease_information (
    disease_id,
    definition
)
SELECT
    d.disease_id,
    %s
FROM diseases d
WHERE d.doid = %s

ON CONFLICT (disease_id)
DO UPDATE SET
    definition = EXCLUDED.definition;
"""


processed = 0

for _, row in df.iterrows():

    definition = row["definition"]

    # Convert pandas NaN to PostgreSQL NULL
    if pd.isna(definition):
        definition = None

    cur.execute(
        sql,
        (
            definition,
            row["doid"]
        )
    )

    processed += 1


conn.commit()


 
# Verify
 

cur.execute("""
    SELECT COUNT(*)
    FROM disease_information
""")

total_information = cur.fetchone()[0]


cur.execute("""
    SELECT COUNT(*)
    FROM disease_information
    WHERE definition IS NOT NULL
""")

definitions = cur.fetchone()[0]


cur.execute("""
    SELECT COUNT(*)
    FROM diseases d
    LEFT JOIN disease_information di
        ON d.disease_id = di.disease_id
    WHERE di.disease_id IS NULL
""")

missing_rows = cur.fetchone()[0]


print("\n" + "=" * 60)
print("IMPORT COMPLETE")
print("=" * 60)

print(f"DO records processed:       {processed}")
print(f"Disease information rows:   {total_information}")
print(f"Definitions populated:      {definitions}")
print(f"Diseases without info row:  {missing_rows}")

print("=" * 60)


cur.close()
conn.close()