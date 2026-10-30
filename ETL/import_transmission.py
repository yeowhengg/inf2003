import pandas as pd
import psycopg2


CSV_FILE = "data/transmission_clean.csv"

DB_CONFIG = {
    "host": "localhost",
    "database": "disease_wiki",
    "user": "postgres",
    "password": "password",
    "port": 5432
}


df = pd.read_csv(CSV_FILE)

print("=" * 60)
print("TRANSMISSION IMPORT")
print("=" * 60)
print(f"CSV relationships:   {len(df)}")
print(f"Unique transmissions:{df['transmission'].nunique()}")
print(f"Unique diseases:     {df['doid'].nunique()}")


conn = psycopg2.connect(**DB_CONFIG)
cur = conn.cursor()


 
# 1. Insert unique transmission methods
 

for transmission in df["transmission"].dropna().unique():

    cur.execute(
        """
        INSERT INTO transmission_methods (
            name
        )
        VALUES (%s)
        ON CONFLICT (name) DO NOTHING;
        """,
        (transmission,)
    )


 
# 2. Create disease ↔ transmission relationships
 

relationship_count = 0

for _, row in df.iterrows():

    cur.execute(
        """
        INSERT INTO disease_transmission (
            disease_id,
            transmission_id
        )
        SELECT
            d.disease_id,
            t.transmission_id
        FROM diseases d
        JOIN transmission_methods t
            ON t.name = %s
        WHERE d.doid = %s

        ON CONFLICT (disease_id, transmission_id)
        DO NOTHING;
        """,
        (
            row["transmission"],
            row["doid"]
        )
    )

    relationship_count += 1


conn.commit()


print("\nRelationships processed:", relationship_count)


 
# 3. Verify
 

cur.execute("""
    SELECT COUNT(*)
    FROM transmission_methods
""")
transmission_count = cur.fetchone()[0]

cur.execute("""
    SELECT COUNT(*)
    FROM disease_transmission
""")
relationship_count = cur.fetchone()[0]

cur.execute("""
    SELECT COUNT(DISTINCT disease_id)
    FROM disease_transmission
""")
disease_count = cur.fetchone()[0]


print("Transmission methods:      ", transmission_count)
print("Relationships in database: ", relationship_count)
print("Diseases represented:      ", disease_count)


cur.close()
conn.close()

print("=" * 60)
print("TRANSMISSION IMPORT COMPLETE")
print("=" * 60)