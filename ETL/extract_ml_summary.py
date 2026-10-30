import requests
import pandas as pd
import xml.etree.ElementTree as ET
import re
import html
import os
import time

INPUT = "data/medlineplus_topics.csv"
OUTPUT = "data/medlineplus_summaries.csv"

API_URL = "https://wsearch.nlm.nih.gov/ws/query"


def clean_text(text):
    if not text:
        return ""

    text = html.unescape(text)

    # Remove HTML tags
    text = re.sub(r"<[^>]+>", " ", text)

    
    text = re.sub(r"\s+", " ", text)

    return text.strip()


def normalize_title(text):
    if not text:
        return ""

    text = clean_text(text)

    
    text = re.sub(r"\s*\(\s*", "(", text)
    text = re.sub(r"\s*\)\s*", ")", text)

    text = re.sub(r"\s+", " ", text)

    return text.strip().lower()


def get_summary(topic, expected_url):
    response = requests.get(
        API_URL,
        params={
            "db": "healthTopics",
            "term": topic,
            "retmax": 10
        },
        timeout=30
    )

    response.raise_for_status()

    root = ET.fromstring(response.text)

    candidates = []

    for document in root.findall(".//document"):

        contents = {}

        for content in document.findall("./content"):
            name = content.attrib.get("name")

            if name:
                contents[name] = content.text or ""

        title = clean_text(
            contents.get("title", "")
        )

        url = contents.get("url", "")

        if not url:
            url = document.attrib.get("url", "")

        summary = clean_text(
            contents.get("FullSummary", "")
        )

        candidates.append({
            "title": title,
            "url": url,
            "summary": summary
        })

     
    # First: match the exact URL we already selected
     

    for candidate in candidates:

        if candidate["url"] == expected_url:

            return candidate

     
    # Second: normalized title match
     

    target = normalize_title(topic)

    for candidate in candidates:

        candidate_title = normalize_title(
            candidate["title"]
        )

        if candidate_title == target:

            return candidate

     
    # Third: partial title match
     

    for candidate in candidates:

        candidate_title = normalize_title(
            candidate["title"]
        )

        if (
            target in candidate_title
            or candidate_title in target
        ):

            return candidate

    return None


df = pd.read_csv(INPUT)

results = []

print("=" * 70)
print("MEDLINEPLUS FULL SUMMARY EXTRACTION")
print("=" * 70)


for _, row in df.iterrows():

    disease = row["disease_name"]
    topic = row["selected_topic"]
    expected_url = row["url"]

    print()
    print(f"{disease}")
    print(f"  Topic: {topic}")

    try:

        result = get_summary(
            topic,
            expected_url
        )

        if result:

            print(
                f"  Selected title: {result['title']}"
            )

            print(
                f"  Summary length: "
                f"{len(result['summary'])} characters"
            )

            results.append({
                "disease_name": disease,
                "selected_topic": topic,
                "medlineplus_title": result["title"],
                "source_url": result["url"],
                "full_summary": result["summary"]
            })

        else:

            print(
                "  WARNING: No matching topic found"
            )

            results.append({
                "disease_name": disease,
                "selected_topic": topic,
                "medlineplus_title": "",
                "source_url": expected_url,
                "full_summary": ""
            })

    except Exception as e:

        print(f"  ERROR: {e}")

        results.append({
            "disease_name": disease,
            "selected_topic": topic,
            "medlineplus_title": "",
            "source_url": expected_url,
            "full_summary": ""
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
print("=" * 70)
print("COMPLETE")
print("=" * 70)

print(
    f"Diseases processed: {len(out)}"
)

print(
    f"Summaries obtained: "
    f"{(out['full_summary'].str.len() > 0).sum()}"
)

print(f"Saved: {OUTPUT}")