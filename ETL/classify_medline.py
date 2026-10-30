import pandas as pd
import re
import os

INPUT = "data/medlineplus_matches.csv"
OUTPUT = "data/medlineplus_classified.csv"


def normalize(text):
    if pd.isna(text):
        return ""

    text = str(text).lower()

    # Remove punctuation
    text = re.sub(r"[^a-z0-9\s]", " ", text)

    # Normalize whitespace
    text = re.sub(r"\s+", " ", text).strip()

    return text


df = pd.read_csv(INPUT)

# Normalize disease names
df["disease_norm"] = df["disease_name"].apply(normalize)

df["title_norm"] = df["medlineplus_title"].apply(normalize)

df["alt_norm"] = df["alt_titles"].fillna("").apply(
    lambda x: " | ".join(
        normalize(v)
        for v in str(x).split("|")
    )
)


def classify(group):

    disease = group["disease_norm"].iloc[0]

     
    # 1. Exact title match
     

    exact_title = group[
        group["title_norm"] == disease
    ]

    if len(exact_title) > 0:

        row = exact_title.iloc[0]

        return pd.Series({
            "selected_title":
                row["medlineplus_title"],

            "selected_url":
                row["medlineplus_url"],

            "match_type":
                "exact_title",

            "match_status":
                "matched"
        })

    
    # 2. Exact alternate-title match
     

    for _, row in group.iterrows():

        if not row["alt_norm"]:
            continue

        alternatives = [
            x.strip()
            for x in row["alt_norm"].split("|")
        ]

        if disease in alternatives:

            return pd.Series({
                "selected_title":
                    row["medlineplus_title"],

                "selected_url":
                    row["medlineplus_url"],

                "match_type":
                    "exact_alt_title",

                "match_status":
                    "matched"
            })

     
    # 3. No exact match
     

    return pd.Series({
        "selected_title": None,
        "selected_url": None,
        "match_type": "none",
        "match_status": "review"
    })


classified = (
    df.groupby(
        ["doid", "disease_name"],
        as_index=False,
        group_keys=False
    )
    .apply(classify)
    .reset_index(drop=True)
)

classified.to_csv(
    OUTPUT,
    index=False
)

print("\n========================================")
print("MEDLINEPLUS MATCHING")
print("========================================")

print(
    classified["match_status"].value_counts()
)

print("\nMatched diseases:")

print(
    classified[
        classified["match_status"] == "matched"
    ][
        [
            "doid",
            "disease_name",
            "selected_title",
            "match_type"
        ]
    ].to_string(index=False)
)

print("\nDiseases requiring review:")

print(
    classified[
        classified["match_status"] == "review"
    ][
        [
            "doid",
            "disease_name"
        ]
    ].to_string(index=False)
)

print(
    f"\nSaved: {OUTPUT}"
)