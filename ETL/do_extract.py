import pandas as pd
import requests
import time

 
# CONFIG
 

INPUT_FILE = "data/selected_diseases.csv"

SPARQL_URL = "https://sparql.disease-ontology.org/"

OUTPUT_FILE = "data/disease_ontology_metadata.csv"

 
# LOAD SELECTED DISEASES
 

df = pd.read_csv(INPUT_FILE)

print(f"Loaded {len(df)} selected diseases")

doids = df["doid"].tolist()

# Convert:
# DOID:399
# into:
# http://purl.obolibrary.org/obo/DOID_399

doid_iris = [
    f"http://purl.obolibrary.org/obo/{doid.replace(':', '_')}"
    for doid in doids
]

 
# BUILD SPARQL QUERY
 

values = " ".join(
    f"<{iri}>"
    for iri in doid_iris
)

query = f"""
PREFIX doid: <http://purl.obolibrary.org/obo/DOID_>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX obo: <http://www.geneontology.org/formats/oboInOwl#>
PREFIX IAO: <http://purl.obolibrary.org/obo/IAO_>

SELECT DISTINCT
    ?disease
    ?name
    ?definition
WHERE {{

    VALUES ?disease {{
        {values}
    }}

    ?disease rdfs:label ?name .

    OPTIONAL {{
        ?disease IAO:0000115 ?definition .
    }}
}}
"""

 
# SEND QUERY
 

print("Querying Disease Ontology SPARQL endpoint...")

headers = {
    "Accept": "text/csv"
}

response = requests.post(
    SPARQL_URL,
    data={
        "query": query
    },
    headers=headers,
    timeout=120
)

print("HTTP status:", response.status_code)

if response.status_code != 200:
    print(response.text[:2000])
    raise SystemExit("SPARQL request failed")

 
# SAVE RESULTS
 

from io import StringIO

results = pd.read_csv(StringIO(response.text))

print(f"Retrieved {len(results)} Disease Ontology records")

# Convert DO IRI back to DOID
results["doid"] = (
    results["disease"]
    .str.extract(r"DOID_(.+)")[0]
    .apply(lambda x: f"DOID:{x}" if pd.notna(x) else None)
)

# Rename columns
results = results.rename(
    columns={
        "name": "disease_name",
        "definition": "definition"
    }
)

# Keep useful columns
results = results[
    [
        "doid",
        "disease_name",
        "definition"
    ]
]

 
# MERGE WITH ORIGINAL LIST
 

final = df[
    ["doid", "disease_name"]
].merge(
    results,
    on="doid",
    how="left",
    suffixes=("_selected", "_do")
)

# Prefer the selected disease name
final["disease_name"] = final["disease_name_selected"]

final = final[
    [
        "doid",
        "disease_name",
        "definition"
    ]
]

 
# STATUS
 

final["status"] = final["definition"].apply(
    lambda x: "matched" if pd.notna(x) and str(x).strip() else "no_definition"
)

print("\nResults:")
print(final["status"].value_counts())

print("\nMissing definitions:")

missing = final[
    final["status"] != "matched"
]

for _, row in missing.iterrows():
    print(
        row["doid"],
        "-",
        row["disease_name"]
    )

 
# SAVE



import os

os.makedirs("do_data", exist_ok=True)

final.to_csv(
    OUTPUT_FILE,
    index=False
)

print("\nSaved:")
print(OUTPUT_FILE)