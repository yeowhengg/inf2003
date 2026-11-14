"""Join reviewed disease mappings to WHO measurements for MongoDB."""

import argparse
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parents[1] / "data"
WHO_FILE = DATA / "who_statistics.csv"
MAPPING_FILE = DATA / "final_mappings.csv"
OUTPUT_FILE = DATA / "mongodb_observations.csv"


class NoWhoMapping(ValueError):
    """The reviewed mappings contain no entry for the selected disease."""


def load_mappings(mapping_file=MAPPING_FILE, doid=None):
    """Read the project's reviewed disease-to-indicator associations."""
    mapping = pd.read_csv(mapping_file, dtype={"doid": str, "indicator_code": str})
    if not {"doid", "indicator_code"}.issubset(mapping.columns):
        raise ValueError("final_mappings.csv needs doid and indicator_code columns.")
    for field in ("doid", "indicator_code"):
        mapping[field] = mapping[field].str.strip()
        if mapping[field].isna().any() or mapping[field].eq("").any():
            raise ValueError(f"The mapping file contains an empty {field}.")
    if doid:
        mapping = mapping[mapping["doid"] == doid]
    if mapping.empty:
        raise NoWhoMapping(
            "No reviewed WHO indicator mapping exists for this disease in final_mappings.csv."
        )
    metadata = [
        "doid",
        "disease_name",
        "indicator_code",
        "indicator_name",
        "relationship",
        "relationship_type",
    ]
    mapping = mapping[
        [field for field in metadata if field in mapping.columns]
    ].drop_duplicates()
    if mapping.duplicated(["doid", "indicator_code"]).any():
        raise ValueError(
            "The mapping file has conflicting entries for the same disease and indicator."
        )
    return mapping.astype(object).where(pd.notna(mapping), None)


def join_observations(who, mapping):
    """Use the same preparation for downloaded WHO data and offline CSV inputs."""
    who = who.copy()
    # Preserve decimal text until import_mdb converts it to Python floats. This
    # avoids rounding an existing measurement differently while reading a CSV.
    required = {"indicator_code", "location_type", "location", "year", "value"}
    if missing := required - set(who.columns):
        raise ValueError(
            "who_statistics.csv is missing columns: " + ", ".join(sorted(missing))
        )
    who["indicator_code"] = who["indicator_code"].str.strip()
    # Mapping metadata wins when both files carry labels. Keep every other WHO
    # column, including population dimensions and source observation identifiers.
    overlap = (set(mapping.columns) & set(who.columns)) - {"indicator_code"}
    frame = mapping.merge(
        who.drop(columns=list(overlap)), on="indicator_code", how="inner"
    )
    if frame.empty:
        raise ValueError(
            "The WHO CSV has no observations for this disease's mapped indicators."
        )
    if "indicator_name" not in frame.columns:
        raise ValueError(
            "An indicator_name column is required in the WHO CSV or mapping file."
        )
    for field in ("indicator_name", "location_type", "location"):
        if (
            frame[field].isna().any()
            or frame[field].astype(str).str.strip().eq("").any()
        ):
            raise ValueError(f"The prepared WHO data contains an empty {field}.")
        frame[field] = frame[field].astype(str).str.strip()
    frame["location_type"] = frame["location_type"].str.upper()
    years = pd.to_numeric(frame["year"], errors="coerce")
    if not (years.between(1900, 2100) & years.mod(1).eq(0)).all():
        raise ValueError("WHO years must be whole numbers between 1900 and 2100.")
    frame["year"] = years.astype(int)
    for field in (
        "low",
        "high",
        "relationship",
        "relationship_type",
        "comments",
        "data_source",
    ):
        if field not in frame.columns:
            frame[field] = None
    frame = frame.drop_duplicates()
    return frame.astype(object).where(pd.notna(frame), None)


def prepare_observations(who_file=WHO_FILE, mapping_file=MAPPING_FILE, doid=None):
    """Prepare the existing offline snapshot without making network requests."""
    mapping = load_mappings(mapping_file, doid)
    who = pd.read_csv(
        who_file,
        dtype={
            field: str
            for field in ("indicator_code", "location", "value", "low", "high")
        },
        low_memory=False,
    )
    return join_observations(who, mapping)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--doid", help="Prepare only this disease, e.g. DOID:1612")
    args = parser.parse_args()
    observations = prepare_observations(doid=args.doid)
    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
    observations.to_csv(OUTPUT_FILE, index=False)
    print(
        f"Prepared {len(observations):,} observations for {observations.doid.nunique()} diseases."
    )
    print(f"Saved to {OUTPUT_FILE}")
