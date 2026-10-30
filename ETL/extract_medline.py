import requests
import pandas as pd
import xml.etree.ElementTree as ET
import re
import os
import time

API_URL = "https://wsearch.nlm.nih.gov/ws/query"

INPUT = "data/medlineplus_classified.csv"
OUTPUT = "data/medlineplus_topics.csv"


# Final source selection
SOURCE_SELECTION = {
    "Japanese encephalitis": "Encephalitis",
    "alcohol use disorder": "Alcohol Use Disorder (AUD)",
    "alcoholic psychosis": "Alcohol Use Disorder (AUD)",
    "chlamydia": "Chlamydia Infections",
    "congenital syphilis": "Syphilis",
    "cutaneous leishmaniasis": "Leishmaniasis",
    "drug dependence": "Drug Use and Addiction",
    "extrapulmonary tuberculosis": "Tuberculosis",
    "heart disease": "Heart Diseases",
    "hepatitis D": "Hepatitis",
    "liver disease": "Liver Diseases",
    "myelitis": "Spinal Cord Diseases",
    "oral cavity cancer": "Oral Cancer",
    "oropharynx cancer": "Throat Cancer",
    "pharynx cancer": "Throat Cancer",
    "pulmonary tuberculosis": "Tuberculosis",
    "rectum cancer": "Colorectal Cancer",
    "trachoma": "Eye Infections",
    "vascular disease": "Vascular Diseases",
    "visceral leishmaniasis": "Leishmaniasis",
}


def clean_html(text):
    if not text:
        return ""

    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def search_topic(title):
    response = requests.get(
        API_URL,
        params={
            "db": "healthTopics",
            "term": title,
            "retmax": 10
        },
        timeout=30
    )

    response.raise_for_status()

    root = ET.fromstring(response.text)

    candidates = []

    for document in root.findall(".//document"):

        rank = document.attrib.get("rank")

        contents = {}

        for content in document.findall("./content"):
            name = content.attrib.get("name")

            if name:
                contents[name] = content.text or ""

        
        url = contents.get("url", "")

        if not url:
            url = document.attrib.get("url", "")

        result_title = clean_html(
            contents.get("title", "")
        )

        alt_titles = clean_html(
            contents.get("altTitle", "")
        )

        candidates.append({
            "rank": rank,
            "title": result_title,
            "alt_titles": alt_titles,
            "url": url
        })

    return candidates


def normalize(text):
    if not text:
        return ""

    text = text.lower()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text)

    return text.strip()


df = pd.read_csv(INPUT)

results = []

print("=" * 60)
print("MEDLINEPLUS TOPIC SELECTION")
print("=" * 60)


for disease, topic in SOURCE_SELECTION.items():

    print()
    print(f"{disease} -> {topic}")

    candidates = search_topic(topic)

    target = normalize(topic)

    selected = None

    for candidate in candidates:

        title = normalize(candidate["title"])
        alt = normalize(candidate["alt_titles"])

        if title == target or target in alt.split("|"):
            selected = candidate
            break

    if selected is None and candidates:
        selected = candidates[0]

    if selected:

        print(
            f"  Selected: {selected['title']}"
        )

        print(
            f"  URL: {selected['url']}"
        )

        results.append({
            "disease_name": disease,
            "selected_topic": topic,
            "selected_title": selected["title"],
            "alt_titles": selected["alt_titles"],
            "url": selected["url"],
            "status": "selected"
        })

    else:

        print("  NO RESULT")

        results.append({
            "disease_name": disease,
            "selected_topic": topic,
            "selected_title": "",
            "alt_titles": "",
            "url": "",
            "status": "no_result"
        })

    time.sleep(0.25)


out = pd.DataFrame(results)

os.makedirs(
    os.path.dirname(OUTPUT),
    exist_ok=True
)

out.to_csv(
    OUTPUT,
    index=False
)

print()
print("=" * 60)
print(f"Saved: {OUTPUT}")
print("=" * 60)