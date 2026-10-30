import requests

SPARQL_URL = "https://sparql.disease-ontology.org/"

query = """
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>

SELECT DISTINCT
    ?disease
    ?disease_name
    ?relationship
    ?target
    ?target_name
WHERE {

    GRAPH <http://purl.obolibrary.org/obo/doid/doid-merged.owl> {

        VALUES ?disease {
            <http://purl.obolibrary.org/obo/DOID_399>
        }

        ?disease rdfs:label ?disease_name .

        ?disease ?relationship ?target .

        ?target rdfs:label ?target_name .
    }
}
LIMIT 100
"""

response = requests.post(
    SPARQL_URL,
    data={"query": query},
    headers={"Accept": "text/csv"},
    timeout=120
)

print("HTTP:", response.status_code)

if response.status_code != 200:
    print(response.text[:5000])
    raise SystemExit()

print("\nRESULT:")
print(response.text[:20000])