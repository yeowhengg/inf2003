import pandas as pd

WHO_FILE = "data/who_statistics.csv"
MAPPING_FILE = "data/final_mappings.csv"





print("Loading WHO statistics...")

who = pd.read_csv(
    WHO_FILE,
    low_memory=False
)

print(f"WHO records: {len(who):,}")


print("Loading final mappings...")

mapping = pd.read_csv(MAPPING_FILE)

valid_indicators = set(
    mapping["indicator_code"]
)


print(
    f"Final indicators: "
    f"{len(valid_indicators)}"
)


# Keep only indicators used by our disease wiki
filtered = who[
    who["indicator_code"].isin(
        valid_indicators
    )
].copy()


# Add disease information.
# One indicator can be associated with multiple diseases,
# so merge using the final mapping.
mongodb_data = mapping.merge(
    filtered,
    on="indicator_code",
    how="inner"
)


# Select MongoDB fields
columns = [
    "doid",
    "disease_name",
    "indicator_code",
    "indicator_name",
    "relationship",
    "relationship_type",
    "location_type",
    "location",
    "year",
    "value",
    "low",
    "high",
    "comments",
    "data_source"
]

columns = [
    c for c in columns
    if c in mongodb_data.columns
]

mongodb_data = mongodb_data[
    columns
].drop_duplicates()


mongodb_data.to_csv(
    OUTPUT_FILE,
    index=False
)


print("\n================================")
print("MONGODB DATA PREPARED")
print("================================")

print(
    f"MongoDB records: "
    f"{len(mongodb_data):,}"
)

print(
    f"Diseases: "
    f"{mongodb_data['disease_name'].nunique()}"
)

print(
    f"Indicators: "
    f"{mongodb_data['indicator_code'].nunique()}"
)

print(
    f"Locations: "
    f"{mongodb_data['location'].nunique()}"
)

print(
    f"Years: "
    f"{mongodb_data['year'].nunique()}"
)

print(f"\nSaved to: {OUTPUT_FILE}")