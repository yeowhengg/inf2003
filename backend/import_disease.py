"""Small, single-disease version of the reference-data ETL.

This module handles PostgreSQL reference imports. WHO statistics are imported
separately by the reusable ETL scripts and queried by the observations module.
"""

import html
import json
import re
import xml.etree.ElementTree as ET
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from models.disease_model import Disease, DiseaseInformation, PendingDiseaseCleanup

OLS = "https://www.ebi.ac.uk/ols4/api"
MEDLINE = "https://wsearch.nlm.nih.gov/ws/query"


def read_source(url, parameters):
    request = Request(
        f"{url}?{urlencode(parameters)}", headers={"User-Agent": "DiseaseWiki/1.0"}
    )
    try:
        with urlopen(request, timeout=15) as response:
            data = response.read(2_000_001)
    except (URLError, OSError) as exc:
        raise HTTPException(
            502, "The reference source is unavailable. Please try again later."
        ) from exc
    if len(data) > 2_000_000:
        raise HTTPException(502, "The reference source returned too much data.")
    return data


def plain_text(value):
    # Source HTML is stored and displayed as text, never inserted into the page.
    return re.sub(
        r"\s+", " ", html.unescape(re.sub(r"</?[A-Za-z][^>]*>", " ", value or ""))
    ).strip()


def ontology(path, parameters):
    try:
        result = json.loads(read_source(f"{OLS}/{path}", parameters))
        if not isinstance(result, dict):
            raise ValueError("Expected an object")
        return result
    except ValueError as exc:
        raise HTTPException(
            502, "Disease Ontology returned an invalid response."
        ) from exc


def disease_record(term):
    descriptions = term.get("description") or []
    return {
        "doid": term["obo_id"],
        "name": plain_text(term["label"])[:255],
        "definition": max(
            (plain_text(text) for text in descriptions), key=len, default=""
        ),
        "source_url": "https://www.ebi.ac.uk/ols4/ontologies/doid/classes?"
        + urlencode(
            {
                "iri": "http://purl.obolibrary.org/obo/"
                + term["obo_id"].replace(":", "_")
            }
        ),
    }


def search_diseases(query):
    result = ontology(
        "search",
        {
            "q": query,
            "ontology": "doid",
            "rows": 8,
            "queryFields": "label,synonym,obo_id",
            "type": "class",
            "obsoletes": "false",
        },
    )
    return [
        disease_record(term)
        for term in result.get("response", {}).get("docs", [])
        if re.fullmatch(r"DOID:[0-9]+", term.get("obo_id", ""))
        and term.get("label")
        and not term.get("is_obsolete")
    ]


def get_disease(doid):
    result = ontology("ontologies/doid/terms", {"obo_id": doid})
    for term in result.get("_embedded", {}).get("terms", []):
        if term.get("obo_id") == doid and not term.get("is_obsolete"):
            return disease_record(term)
    raise HTTPException(404, "No active disease was found for this DOID.")


def split_sections(summary):
    """Extract the same labelled sections used by the original Medline ETL."""
    # Keep paragraph boundaries so words such as "can" inside prose are not
    # mistaken for the start of the next question heading.
    paragraphs = re.sub(
        r"</?(?:p|h[1-6]|ul|ol|li)\b[^>]*>", "\n", summary or "", flags=re.I
    )
    text = "\n".join(plain_text(line) for line in paragraphs.splitlines())
    sections = {
        key: None
        for key in ("definition", "cause", "diagnosis", "treatment", "prevention")
    }
    headings = list(
        re.finditer(
            r"^(?:What (?:is|are|causes)|Who (?:is|are)|How (?:is|are|can)|Can)\s+[^\n?]{1,180}\?",
            text,
            re.I | re.M,
        )
    )
    for index, heading in enumerate(headings):
        title = heading.group().lower()
        field = None
        if "symptom" in title:
            continue
        for word, candidate in (
            ("treat", "treatment"),
            ("diagnos", "diagnosis"),
            ("screen", "diagnosis"),
            ("prevent", "prevention"),
            ("caus", "cause"),
        ):
            if word in title:
                field = candidate
                break
        if field is None and title.startswith(("what is ", "what are ")):
            field = "definition"
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        if field and not sections[field]:
            sections[field] = plain_text(text[heading.end() : end]) or None
    return sections


def get_medline(name):
    raw = read_source(
        MEDLINE,
        {"db": "healthTopics", "term": name, "retmax": 5, "tool": "diseasewiki"},
    )
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():
        raise HTTPException(502, "MedlinePlus returned an invalid response.")
    try:
        root = ET.fromstring(raw)
    except ET.ParseError as exc:
        raise HTTPException(502, "MedlinePlus returned an invalid response.") from exc
    normalise = lambda text: " ".join(
        re.findall(r"[a-z0-9]+", plain_text(text).lower())
    )
    for document in root.findall(".//document"):
        titles = [
            node.text or ""
            for node in document.findall("content")
            if node.get("name", "").lower() in {"title", "alttitle"}
        ]
        url = document.get("url", "")
        if normalise(name) not in [
            normalise(title) for title in titles
        ] or not re.fullmatch(r"https://medlineplus\.gov/[A-Za-z0-9/_\-.]+", url):
            continue
        summary = next(
            (
                node.text
                for node in document.findall("content")
                if node.get("name", "").lower() == "fullsummary"
            ),
            "",
        )
        return {**split_sections(summary), "source_url": url}
    return None


def import_disease(db, doid, include_medline=True):
    existing = db.query(Disease).filter_by(doid=doid).with_for_update().first()
    if existing:
        return {
            "disease_id": existing.disease_id,
            "name": existing.name,
            "created": False,
            "notes": [],
        }

    cleanup = (
        db.query(PendingDiseaseCleanup).filter_by(doid=doid).with_for_update().first()
    )
    if cleanup is not None and cleanup.cleanup_pending:
        raise HTTPException(
            409,
            "Finish this disease's pending statistics cleanup before importing it again.",
        )

    # Re-fetch by identifier so the browser cannot submit invented source text.
    record = get_disease(doid)
    medline, notes = None, []
    if include_medline:
        try:
            medline = get_medline(record["name"])
            if medline is None:
                notes.append(
                    "No exact MedlinePlus topic matched; Disease Ontology information was added."
                )
        except HTTPException:
            notes.append(
                "MedlinePlus was unavailable; Disease Ontology information was added."
            )

    sections = medline or {}
    definition = record["definition"] or sections.get("definition")
    source = (
        ("Disease Ontology" if record["definition"] else "MedlinePlus")
        if definition
        else None
    )
    disease = Disease(doid=doid, name=record["name"])
    try:
        if cleanup is not None:
            db.delete(cleanup)
        db.add(disease)
        db.flush()
        db.add(
            DiseaseInformation(
                disease_id=disease.disease_id,
                definition=definition,
                content_source=source,
                source=(
                    "Disease Ontology + MedlinePlus" if medline else "Disease Ontology"
                ),
                source_url=sections.get("source_url") or record["source_url"],
                **{
                    field: sections.get(field)
                    for field in ("cause", "diagnosis", "treatment", "prevention")
                },
                **{
                    f"{field}_source": "MedlinePlus" if sections.get(field) else None
                    for field in ("cause", "diagnosis", "treatment", "prevention")
                },
            )
        )
        db.flush()
        disease_id = disease.disease_id
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        # UNIQUE(doid) also protects two users importing the same disease at once.
        existing = (
            db.query(Disease).filter_by(doid=doid).first()
            if isinstance(exc, IntegrityError)
            else None
        )
        if existing:
            return {
                "disease_id": existing.disease_id,
                "name": existing.name,
                "created": False,
                "notes": [],
            }
        raise HTTPException(
            503, "The disease could not be saved. Check PostgreSQL and retry."
        ) from exc
    return {
        "disease_id": disease_id,
        "name": record["name"],
        "created": True,
        "notes": notes,
    }
