import pandas as pd
import psycopg2

CSV_FILE = "data/generated_disease_information.csv"

DB_CONFIG = {
    "host": "localhost",
    "database": "disease_wiki",
    "user": "postgres",
    "password": "password",
    "port": 5432,
}

df = pd.read_csv(CSV_FILE, keep_default_na=False)

print("=" * 60)
print("GENERATED DISEASE INFORMATION IMPORT")
print("=" * 60)
print(f"CSV records: {len(df)}")

conn = psycopg2.connect(**DB_CONFIG)
cur = conn.cursor()

sql = """
UPDATE disease_information di
SET
    cause = COALESCE(NULLIF(di.cause, ''), NULLIF(%s, '')),
    diagnosis = COALESCE(NULLIF(di.diagnosis, ''), NULLIF(%s, '')),
    treatment = COALESCE(NULLIF(di.treatment, ''), NULLIF(%s, '')),
    prevention = COALESCE(NULLIF(di.prevention, ''), NULLIF(%s, '')),

    cause_source = CASE
        WHEN di.cause IS NULL AND NULLIF(%s, '') IS NOT NULL
        THEN 'Generated'
        ELSE di.cause_source
    END,

    diagnosis_source = CASE
        WHEN di.diagnosis IS NULL AND NULLIF(%s, '') IS NOT NULL
        THEN 'Generated'
        ELSE di.diagnosis_source
    END,

    treatment_source = CASE
        WHEN di.treatment IS NULL AND NULLIF(%s, '') IS NOT NULL
        THEN 'Generated'
        ELSE di.treatment_source
    END,

    prevention_source = CASE
        WHEN di.prevention IS NULL AND NULLIF(%s, '') IS NOT NULL
        THEN 'Generated'
        ELSE di.prevention_source
    END

FROM diseases d
WHERE di.disease_id = d.disease_id
AND d.name = %s;
"""

processed = 0

for _, row in df.iterrows():

    cur.execute(
        sql,
        (
            row["cause"],
            row["diagnosis"],
            row["treatment"],
            row["prevention"],
            row["cause"],
            row["diagnosis"],
            row["treatment"],
            row["prevention"],
            row["disease_name"],
        ),
    )

    processed += cur.rowcount

conn.commit()

print(f"Records processed: {processed}")

# Check final coverage
cur.execute("""
SELECT
    COUNT(*) AS total,
    COUNT(definition) AS definitions,
    COUNT(cause) AS causes,
    COUNT(diagnosis) AS diagnoses,
    COUNT(treatment) AS treatments,
    COUNT(prevention) AS prevention
FROM disease_information;
""")

result = cur.fetchone()

print("\nFINAL COVERAGE")
print("=" * 60)
print(f"Total diseases:       {result[0]}")
print(f"Definitions:          {result[1]}")
print(f"Causes:               {result[2]}")
print(f"Diagnoses:            {result[3]}")
print(f"Treatments:           {result[4]}")
print(f"Prevention:           {result[5]}")

cur.close()
conn.close()
