import pandas as pd
import requests
import xml.etree.ElementTree as ET
import html
import re
import os
import time

 
# CONFIG
 

INPUT_FILE = "data/selected_diseases.csv"
OUTPUT_FILE = "data/medlineplus_matches.csv"

API_URL = "https://wsearch.nlm.nih.gov/ws/query"

 
# LOAD DISEASES
 

df = pd.read_csv(INPUT_FILE)

print(f"Loaded {len(df)} diseases")

results = []

 
# SEARCH MEDLINEPLUS
 

for index, row in df.iterrows():

    doid = row["doid"]
    disease_name = row["disease_name"]

    print(
        f"[{index + 1}/{len(df)}] "
        f"Searching: {disease_name}"
    )

    params = {
        "db": "healthTopics",
        "term": disease_name,
        "retmax": 5
    }

    try:

        response = requests.get(
            API_URL,
            params=params,
            timeout=30
        )

        if response.status_code != 200:
            print(
                f"  HTTP {response.status_code}"
            )

            results.append({
                "doid": doid,
                "disease_name": disease_name,
                "rank": None,
                "medlineplus_title": None,
                "medlineplus_url": None,
                "status": "api_error"
            })

            continue

        root = ET.fromstring(
            response.text
        )

        documents = root.findall(
            ".//document"
        )

        if not documents:

            print("  No results")

            results.append({
                "doid": doid,
                "disease_name": disease_name,
                "rank": None,
                "medlineplus_title": None,
                "medlineplus_url": None,
                "status": "no_match"
            })

            continue

        # ----------------------------------------------------
        # Store top 5 candidates
        # ----------------------------------------------------

        for document in documents:

            rank = document.attrib.get(
                "rank"
            )

            url = document.attrib.get(
                "url"
            )

            title = ""

            alt_titles = []

            for content in document.findall(
                "content"
            ):

                name = content.attrib.get(
                    "name"
                )

                text = "".join(
                    content.itertext()
                )

                text = html.unescape(
                    text
                )

                # Remove search highlighting
                text = re.sub(
                    r"<[^>]+>",
                    "",
                    text
                )

                text = text.strip()

                if name == "title":
                    title = text

                elif name == "altTitle":
                    alt_titles.append(text)

            # ------------------------------------------------
            # Basic matching
            # ------------------------------------------------

            disease_lower = (
                disease_name.lower()
            )

            title_lower = (
                title.lower()
            )

            alt_lower = " ".join(
                alt_titles
            ).lower()

            if (
                disease_lower == title_lower
                or disease_lower in title_lower
                or disease_lower in alt_lower
            ):
                status = "likely_match"

            else:
                status = "review"

            results.append({
                "doid": doid,
                "disease_name": disease_name,
                "rank": rank,
                "medlineplus_title": title,
                "medlineplus_url": url,
                "alt_titles": " | ".join(
                    alt_titles
                ),
                "status": status
            })

        time.sleep(0.2)

    except Exception as e:

        print(
            f"  ERROR: {e}"
        )

        results.append({
            "doid": doid,
            "disease_name": disease_name,
            "rank": None,
            "medlineplus_title": None,
            "medlineplus_url": None,
            "status": "error"
        })


 
# SAVE
 

output = pd.DataFrame
(results)

os.makedirs(
    "data",
    exist_ok=True
)

output.to_csv(
    OUTPUT_FILE,
    index=False
)

print("\n========================================")
print("RESULTS")
print("========================================")

print(
    output["status"].value_counts()
)

print(
    f"\nTotal candidate records: {len(output)}"
)

print(
    f"Saved: {OUTPUT_FILE}"
)