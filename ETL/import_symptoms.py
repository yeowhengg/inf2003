import pandas as pd
import psycopg2


CSV_FILE = "data/symptoms_clean.csv"

DB_CONFIG = {
    "host": "localhost",
    "database": "disease_wiki",
    "user": "postgres",
    "password": "password",
    "port": 5432
}


df = pd.read_csv(CSV_FILE)

print("=" * 60)
print("SYMPTOM IMPORT")
print("=" * 60)
print(f"CSV relationships: {len(df)}")
print(f"Unique symptoms:   {df['symptom'].nunique()}")
print(f"Unique diseases:   {df['doid'].nunique()}")


conn = psycopg2.connect(**DB_CONFIG)
cur = conn.cursor()


 
# 1. Insert unique symptoms
 

for symptom in df["symptom"].dropna().unique():

    cur.execute(
        """
        INSERT INTO symptoms (name)
        VALUES (%s)
        ON CONFLICT (name) DO NOTHING;
        """,
        (symptom,)
    )


 
# 2. Create disease ↔ symptom relationships
 

relationship_count = 0

for _, row in df.iterrows():

    cur.execute(
        """
        INSERT INTO disease_symptoms (
            disease_id,
            symptom_id
        )
        SELECT
            d.disease_id,
            s.symptom_id
        FROM diseases d
        JOIN symptoms s
            ON s.name = %s
        WHERE d.doid = %s

        ON CONFLICT (disease_id, symptom_id)
        DO NOTHING;
        """,
        (
            row["symptom"],
            row["doid"]
        )
    )

    relationship_count += 1


conn.commit()


print("\nRelationships processed:", relationship_count)


 
# 3. Verify
 

cur.execute("SELECT COUNT(*) FROM symptoms")
symptom_count = cur.fetchone()[0]

cur.execute("SELECT COUNT(*) FROM disease_symptoms")
relationship_count = cur.fetchone()[0]

cur.execute("""
    SELECT COUNT(DISTINCT disease_id)
    FROM disease_symptoms
""")
disease_count = cur.fetchone()[0]


print("Symptoms in database:     ", symptom_count)
print("Relationships in database:", relationship_count)
print("Diseases represented:     ", disease_count)


cur.close()
conn.close()

print("=" * 60)
print("SYMPTOM IMPORT COMPLETE")
print("=" * 60)