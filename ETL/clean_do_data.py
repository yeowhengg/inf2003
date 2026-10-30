import pandas as pd
import os

INPUT_SYMPTOMS = "data/disease_ontology_symptoms.csv"
INPUT_TRANSMISSION = "data/disease_ontology_transmission.csv"

OUTPUT_SYMPTOMS = "data/symptoms_clean.csv"
OUTPUT_TRANSMISSION = "data/transmission_clean.csv"
OUTPUT_AGENTS = "data/infectious_agents.csv"


 
# SYMPTOMS
 

symptoms = pd.read_csv(INPUT_SYMPTOMS)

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

print("Symptoms:")
print(f"  Relationships: {len(symptoms)}")
print(f"  Diseases:      {symptoms.doid.nunique()}")
print(f"  Unique symptoms: {symptoms.symptom.nunique()}")


 
# TRANSMISSION PROCESSES
 

transmission = pd.read_csv(INPUT_TRANSMISSION)

transmission_process = transmission[
    transmission["type"] == "transmission_process"
].copy()

transmission_process = transmission_process[
    [
        "doid",
        "disease_name",
        "transmission_id",
        "transmission"
    ]
]

transmission_process = transmission_process.dropna(
    subset=["transmission"]
)

transmission_process = transmission_process.drop_duplicates()

print("\nTransmission:")
print(f"  Relationships: {len(transmission_process)}")
print(f"  Diseases:      {transmission_process.doid.nunique()}")
print(
    f"  Unique methods: "
    f"{transmission_process.transmission.nunique()}"
)


 
# INFECTIOUS AGENTS
 

agents = transmission[
    transmission["type"] == "infectious_agent"
].copy()

agents = agents[
    [
        "doid",
        "disease_name",
        "transmission_id",
        "transmission"
    ]
]

agents = agents.dropna(
    subset=["transmission"]
)

agents = agents.drop_duplicates()

print("\nInfectious agents:")
print(f"  Relationships: {len(agents)}")
print(f"  Diseases:      {agents.doid.nunique()}")
print(
    f"  Unique agents: "
    f"{agents.transmission.nunique()}"
)


 
# SAVE
 

symptoms.to_csv(
    OUTPUT_SYMPTOMS,
    index=False
)

transmission_process.to_csv(
    OUTPUT_TRANSMISSION,
    index=False
)

agents.to_csv(
    OUTPUT_AGENTS,
    index=False
)

print("\nSaved:")
print(OUTPUT_SYMPTOMS)
print(OUTPUT_TRANSMISSION)
print(OUTPUT_AGENTS)