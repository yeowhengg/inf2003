import pandas as pd
import requests
from io import StringIO
import os

 
# CONFIG
 

INPUT_FILE = "data/selected_diseases.csv"
SPARQL_URL = "https://sparql.disease-ontology.org/"
OUTPUT_DIR = "data"


 
# LOAD SELECTED DISEASES
 

df = pd.read_csv(INPUT_FILE)

print(f"Loaded {len(df)} selected diseases")

doid_values = " ".join(
    f"<http://purl.obolibrary.org/obo/{doid.replace(':', '_')}>"
    for doid in df["doid"]
)

 
# SYMPTOMS
 

print("\n========================================")
print("Extracting symptoms")
print("========================================")

symptom_query = f"""
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX obo: <http://purl.obolibrary.org/obo/>

SELECT DISTINCT
    ?id
    ?label
    ?definition
    ?symp_id
    ?symp_label

FROM <http://purl.obolibrary.org/obo/doid/doid-merged.owl>

WHERE {{

    VALUES ?iri {{
        {doid_values}
    }}

    ?iri a owl:Class ;
        rdfs:label ?label .

    OPTIONAL {{
        ?iri obo:IAO_0000115 ?definition
    }}

    FILTER NOT EXISTS {{
        ?iri owl:deprecated true
    }}

    OPTIONAL {{
        ?iri
            (owl:equivalentClass|rdfs:subClassOf)/
            (owl:intersectionOf|owl:unionOf|rdf:first|rdf:rest)*
            ?restriction .

        ?restriction a owl:Restriction ;
            owl:onProperty obo:RO_0002452 ;
            (owl:intersectionOf|owl:unionOf|rdf:first|rdf:rest|
             owl:someValuesFrom|owl:onClass)*
            ?symp_iri .

        ?symp_iri rdfs:label ?symp_label .
    }}

    BIND(
        REPLACE(
            STR(?iri),
            "^.*DOID_",
            "DOID:"
        ) AS ?id
    )

    BIND(
        REPLACE(
            STR(?symp_iri),
            "^.*SYMP_",
            "SYMP:"
        ) AS ?symp_id
    )
}}
"""

response = requests.post(
    SPARQL_URL,
    data={"query": symptom_query},
    headers={"Accept": "text/csv"},
    timeout=120
)

print("HTTP:", response.status_code)

if response.status_code != 200:
    print(response.text[:5000])
    raise SystemExit("Symptom query failed")

symptoms = pd.read_csv(
    StringIO(response.text)
)

print(f"Raw symptom rows: {len(symptoms)}")

if len(symptoms) > 0:

    symptoms = symptoms.rename(
        columns={
            "id": "doid",
            "label": "disease_name",
            "symp_id": "symptom_id",
            "symp_label": "symptom"
        }
    )

    symptoms = symptoms[
        [
            "doid",
            "disease_name",
            "symptom_id",
            "symptom"
        ]
    ]

    symptoms = symptoms.dropna(
        subset=["symptom"]
    )

    symptoms = symptoms.drop_duplicates()

else:

    symptoms = pd.DataFrame(
        columns=[
            "doid",
            "disease_name",
            "symptom_id",
            "symptom"
        ]
    )

 
# TRANSMISSION
 

print("\n========================================")
print("Extracting transmission")
print("========================================")

transmission_query = f"""
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX owl: <http://www.w3.org/2002/07/owl#>
PREFIX obo: <http://purl.obolibrary.org/obo/>
PREFIX oboInOwl: <http://www.geneontology.org/formats/oboInOwl#>

SELECT DISTINCT
    ?id
    ?label
    ?type
    ?import_iri
    ?import_label
    ?prop_iri
    ?prop_label
    ?source

FROM <http://purl.obolibrary.org/obo/doid/doid-merged.owl>

WHERE {{

    VALUES ?iri {{
        {doid_values}
    }}

    ?iri a owl:Class ;
        oboInOwl:id ?id ;
        rdfs:label ?label ;
        rdfs:subClassOf* obo:DOID_0050117 .

    OPTIONAL {{

        VALUES (?prop_iri ?source_iri ?type) {{

            (
                obo:RO_0002451
                obo:TRANS_0000000
                "transmission_process"
            )

            (
                obo:IDO_0000664
                obo:NCBITaxon_1
                "infectious_agent"
            )

            (
                obo:RO_0002451
                obo:NCBITaxon_1
                "transmitted_by"
            )
        }}

        ?iri
            (owl:equivalentClass|rdfs:subClassOf)/
            (owl:intersectionOf|owl:unionOf|rdf:first|rdf:rest)*
            ?restriction .

        ?restriction a owl:Restriction ;
            owl:onProperty ?prop_iri ;
            (owl:intersectionOf|owl:unionOf|rdf:first|rdf:rest|
             owl:someValuesFrom|owl:onClass)*
            ?import_iri .

        ?import_iri rdfs:label ?import_label ;
            rdfs:subClassOf* ?source_iri .

        ?prop_iri rdfs:label ?prop_label .

        ?source_iri rdfs:label ?source .
    }}
}}
"""

response = requests.post(
    SPARQL_URL,
    data={"query": transmission_query},
    headers={"Accept": "text/csv"},
    timeout=120
)

print("HTTP:", response.status_code)

if response.status_code != 200:
    print(response.text[:5000])
    raise SystemExit("Transmission query failed")

transmission = pd.read_csv(
    StringIO(response.text)
)

print(f"Raw transmission rows: {len(transmission)}")

if len(transmission) > 0:

    transmission = transmission.rename(
        columns={
            "id": "doid",
            "label": "disease_name",
            "import_iri": "transmission_id",
            "import_label": "transmission"
        }
    )

    transmission = transmission[
        [
            "doid",
            "disease_name",
            "type",
            "transmission_id",
            "transmission",
            "prop_label"
        ]
    ]

    transmission = transmission.dropna(
        subset=["transmission"]
    )

    transmission = transmission.drop_duplicates()

else:

    transmission = pd.DataFrame(
        columns=[
            "doid",
            "disease_name",
            "type",
            "transmission_id",
            "transmission",
            "prop_label"
        ]
    )

 
# SAVE
 

os.makedirs(OUTPUT_DIR, exist_ok=True)

symptom_file = os.path.join(
    OUTPUT_DIR,
    "disease_ontology_symptoms.csv"
)

transmission_file = os.path.join(
    OUTPUT_DIR,
    "disease_ontology_transmission.csv"
)

symptoms.to_csv(
    symptom_file,
    index=False
)

transmission.to_csv(
    transmission_file,
    index=False
)

 
# RESULTS
 

print("\n========================================")
print("RESULTS")
print("========================================")

print(
    f"Symptoms:     {symptoms['doid'].nunique()}/{len(df)} diseases"
)

print(
    f"Transmission: {transmission['doid'].nunique()}/{len(df)} diseases"
)

print(
    f"Symptom relationships:      {len(symptoms)}"
)

print(
    f"Transmission relationships: {len(transmission)}"
)

print("\nSaved:")
print(symptom_file)
print(transmission_file)