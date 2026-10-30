import pandas as pd
import psycopg2

CSV_FILE = "data/mongodb_observations.csv"

# PostgreSQL connection
conn = psycopg2.connect(
    host="localhost",
    port=5432,
    database="disease_wiki",
    user="postgres",
    password="password"
)

df = pd.read_csv(CSV_FILE, keep_default_na=False)

# Get unique location + location_type combinations
locations = (
    df[["location", "location_type"]]
    .drop_duplicates()
    .dropna()
)

print(f"Found {len(locations)} unique locations.")

cur = conn.cursor()

insert_sql = """
INSERT INTO locations (location_code, location_type)
VALUES (%s, %s)
ON CONFLICT (location_code, location_type)
DO NOTHING;
"""

for _, row in locations.iterrows():
    cur.execute(
        insert_sql,
        (
            row["location"],
            row["location_type"]
        )
    )

conn.commit()

cur.execute("SELECT COUNT(*) FROM locations;")
count = cur.fetchone()[0]

print(f"Locations in PostgreSQL: {count}")

cur.close()
conn.close()