import pandas as pd
import psycopg2

DB_NAME = "disease_wiki"
DB_USER = "postgres"
DB_PASSWORD = "password"
DB_HOST = "localhost"
DB_PORT = "5432"

MAPPING_FILE = "final_mappings.csv"

conn = psycopg2.connect(
    dbname=DB_NAME,
    user=DB_USER,
    password=DB_PASSWORD,
    host=DB_HOST,
    port=DB_PORT
)

cursor = conn.cursor()

mappings = pd.read_csv(MAPPING_FILE)

print(f"Loaded {len(mappings)} final mappings")

inserted = 0

for _, row in mappings.iterrows():

    cursor.execute(
        """
        SELECT disease_id
        FROM diseases
        WHERE doid = %s;
        """,
        (row["doid"],)
    )

    disease = cursor.fetchone()

    if disease is None:
        print(f"Missing disease: {row['disease_name']}")
        continue

    disease_id = disease[0]

    cursor.execute(
        """
        SELECT indicator_id
        FROM who_indicators
        WHERE indicator_code = %s;
        """,
        (row["indicator_code"],)
    )

    indicator = cursor.fetchone()

    if indicator is None:
        print(f"Missing indicator: {row['indicator_code']}")
        continue

    indicator_id = indicator[0]

    cursor.execute(
        """
        INSERT INTO disease_indicators (
            disease_id,
            indicator_id,
            relationship,
            relationship_type
        )
        VALUES (%s, %s, %s, %s)
        ON CONFLICT (disease_id, indicator_id)
        DO UPDATE SET
            relationship = EXCLUDED.relationship,
            relationship_type = EXCLUDED.relationship_type;
        """,
        (
            disease_id,
            indicator_id,
            row["relationship"],
            row["relationship_type"]
        )
    )

    inserted += 1

conn.commit()

cursor.close()
conn.close()

print("================================")
print("FINAL MAPPINGS IMPORTED")
print("================================")
print(f"Processed: {inserted}")