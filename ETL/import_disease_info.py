import pandas as pd
import psycopg2


INFO_FILE = "data/disease_information.csv"
DISEASE_FILE = "data/selected_diseases.csv"

DB_CONFIG = {
    "host": "localhost",
    "database": "disease_wiki",
    "user": "postgres",
    "password": "password",
    "port": 5432
}


 
# Load files
 

info_df = pd.read_csv(INFO_FILE)
disease_df = pd.read_csv(DISEASE_FILE)

print("Information records:", len(info_df))
print("Disease records:", len(disease_df))


 
# Add DOID to MedlinePlus data
 

info_df = info_df.merge(
    disease_df[["doid", "disease_name"]],
    on="disease_name",
    how="left"
)


# Check for diseases without DOID
missing_doid = info_df[info_df["doid"].isna()]

if len(missing_doid) > 0:

    print("\nWARNING: Could not find DOID for:")

    print(
        missing_doid["disease_name"]
        .to_string(index=False)
    )

    raise SystemExit(
        "\nFix the disease name mapping before importing."
    )


print("\nDOID mapping successful.")


 
# Connect PostgreSQL
 

conn = psycopg2.connect(**DB_CONFIG)
cur = conn.cursor()


 
# Insert
 

insert_sql = """
INSERT INTO disease_information (
    disease_id,
    definition,
    cause,
    diagnosis,
    treatment,
    prevention,
    source,
    source_url
)
SELECT
    disease_id,
    %s,
    %s,
    %s,
    %s,
    %s,
    %s,
    %s
FROM diseases
WHERE doid = %s

ON CONFLICT (disease_id)
DO UPDATE SET
    definition = EXCLUDED.definition,
    cause = EXCLUDED.cause,
    diagnosis = EXCLUDED.diagnosis,
    treatment = EXCLUDED.treatment,
    prevention = EXCLUDED.prevention,
    source = EXCLUDED.source,
    source_url = EXCLUDED.source_url;
"""


info_df = info_df.where(pd.notna(info_df), None)

processed = 0

for _, row in info_df.iterrows():

    cur.execute(
        insert_sql,
        (
            row["definition"],
            row["cause"],
            row["diagnosis"],
            row["treatment"],
            row["prevention"],
            row["source"],
            row["source_url"],
            row["doid"]
        )
    )

    processed += 1


conn.commit()

print("\n" + "=" * 60)
print("DISEASE INFORMATION IMPORT")
print("=" * 60)
print(f"CSV records: {len(info_df)}")
print(f"Processed:   {processed}")
print("=" * 60)


cur.close()
conn.close()