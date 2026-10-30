import pandas as pd
import re
import os

INPUT = "data/medlineplus_summaries.csv"
OUTPUT = "data/disease_information.csv"


def clean_text(text):
    if pd.isna(text):
        return ""

    text = str(text)
    text = re.sub(r"\s+", " ", text)

    return text.strip()


 
# Identify every question/heading in the MedlinePlus text
 

def find_questions(summary):

    starters = [
        "What is ",
        "What are ",
        "What causes ",
        "Who is ",
        "Who are ",
        "How is ",
        "How are ",
        "How can ",
        "Can ",
    ]

    questions = []

    # Find every question mark
    for match in re.finditer(r"\?", summary):

        question_end = match.end()

        # Look backwards up to 250 characters
        search_start = max(0, match.start() - 250)

        text_before_question = summary[search_start:match.start()]

        # Find the LAST question starter before ?
        candidates = []

        for starter in starters:
            for m in re.finditer(
                re.escape(starter),
                text_before_question,
                flags=re.IGNORECASE
            ):
                candidates.append(
                    (m.start(), starter)
                )

        if not candidates:
            continue

        # Take the closest starter to the ?
        relative_start, starter = max(
            candidates,
            key=lambda x: x[0]
        )

        absolute_start = search_start + relative_start

        question = clean_text(
            summary[absolute_start:question_end]
        )

        questions.append({
            "question": question,
            "start": absolute_start,
            "end": question_end
        })

    return questions


 
# Determine which database field a question belongs to
 

def classify_question(question):

    q = question.lower().strip()

    # Definition
    if q.startswith("what is ") or q.startswith("what are "):
        # Don't classify treatment/symptom questions as definition
        if "treatment" in q:
            return "treatment"

        if "symptom" in q:
            return None

        if "diagnos" in q:
            return "diagnosis"

        if "prevent" in q:
            return "prevention"

        return "definition"

    # Cause
    if "what causes" in q:
        return "cause"

    # Diagnosis
    if "how is" in q and "diagnos" in q:
        return "diagnosis"

    if "how are" in q and "diagnos" in q:
        return "diagnosis"

    if "screening" in q:
        return "diagnosis"

    # Treatment
    if "treatment" in q:
        return "treatment"

    if "treated" in q:
        return "treatment"

    # Prevention
    if "prevented" in q or "prevent" in q:
        return "prevention"

    return None


 
# Extract all sections
 

def extract_sections(summary):

    summary = clean_text(summary)

    fields = {
        "definition": "",
        "cause": "",
        "diagnosis": "",
        "treatment": "",
        "prevention": ""
    }

    if not summary:
        return fields

    questions = find_questions(summary)

    # Debug: show detected headings
    print("\nDetected headings:")

    for q in questions:
        print("  -", q["question"])

    for i, item in enumerate(questions):

        question = item["question"]
        field = classify_question(question)

        if field is None:
            continue

        start = item["end"]

        if i + 1 < len(questions):
            end = questions[i + 1]["start"]
        else:
            end = len(summary)

        content = clean_text(
            summary[start:end]
        )

        if content and not fields[field]:
            fields[field] = content

    return fields


 
# Main
 

print("=" * 70)
print("MEDLINEPLUS SECTION PARSER")
print("=" * 70)

df = pd.read_csv(INPUT)

results = []

for _, row in df.iterrows():

    disease = row["disease_name"]
    topic = row["selected_topic"]
    source_url = row["source_url"]

    summary = clean_text(row["full_summary"])

    sections = extract_sections(summary)

    record = {
        "disease_name": disease,
        "selected_topic": topic,

        "definition": sections["definition"],
        "cause": sections["cause"],
        "diagnosis": sections["diagnosis"],
        "treatment": sections["treatment"],
        "prevention": sections["prevention"],

        "source": "MedlinePlus",
        "source_url": source_url
    }

    results.append(record)

    print(f"\n{disease}")
    print(f"  Topic: {topic}")

    for field in [
        "definition",
        "cause",
        "diagnosis",
        "treatment",
        "prevention"
    ]:
        value = record[field]

        if value:
            print(f"  {field}: {len(value)} characters")
        else:
            print(f"  {field}: NULL")


 
# Save
 

os.makedirs(os.path.dirname(OUTPUT), exist_ok=True)

out = pd.DataFrame(results)

out.to_csv(
    OUTPUT,
    index=False
)

print("\n" + "=" * 70)
print(f"Diseases processed: {len(out)}")
print(f"Saved: {OUTPUT}")
print("=" * 70)