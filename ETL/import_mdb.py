import pandas as pd
from pymongo import MongoClient


 
# MongoDB configuration
 

MONGO_URI = "mongodb://localhost:27017/"

DATABASE_NAME = "disease_wiki"

COLLECTION_NAME = "observations"

INPUT_FILE = "data/mongodb_observations.csv"


 
# Connect to MongoDB
 

client = MongoClient(MONGO_URI)

db = client[DATABASE_NAME]

collection = db[COLLECTION_NAME]

print("Connected to MongoDB")


 
# Clear existing collection
 

collection.delete_many({})

print("Existing observations cleared")


 
# Load CSV
 

df = pd.read_csv(
    INPUT_FILE,
    low_memory=False
)

print(f"Loaded {len(df):,} observations")


 
# Convert rows to MongoDB documents
 

documents = df.to_dict(
    orient="records"
)


 
# Insert
 

if documents:

    result = collection.insert_many(
        documents,
        ordered=False
    )

    print(
        f"Inserted "
        f"{len(result.inserted_ids):,} documents"
    )


 
# Create indexes
 

collection.create_index(
    "indicator_code"
)

collection.create_index(
    "disease_name"
)

collection.create_index(
    "location"
)

collection.create_index(
    "year"
)

collection.create_index(
    [
        ("indicator_code", 1),
        ("location", 1),
        ("year", 1)
    ]
)


 
# Summary
 

print("\n================================")
print("MONGODB IMPORT COMPLETE")
print("================================")

print(
    "Documents:",
    collection.count_documents({})
)

print(
    "Database:",
    DATABASE_NAME
)

print(
    "Collection:",
    COLLECTION_NAME
)

client.close()