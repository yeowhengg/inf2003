"""Download official WHO GHO observations and prepare them for the local wiki.

API reference: https://www.who.int/data/gho/info/gho-odata-api
The GHO endpoint is a legacy WHO interface; field changes fail explicitly.
No reconstructed local measurements are used as a fallback for a failed download.
"""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, urlopen

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ETL.prepare_mdb import DATA, join_observations, load_mappings

API = "https://ghoapi.azureedge.net/api/"
PAGE_SIZE = 1000
MAX_ROWS = 500_000
MAX_RESPONSE_BYTES = 25_000_000
CODE_PATTERN = r"[A-Za-z][A-Za-z0-9_]{0,254}"


class WhoSourceError(RuntimeError):
    """A WHO download failed or returned an incompatible response."""


def _request_json(url):
    # Follow pagination only within the official API, never arbitrary URLs.
    parsed, base = urlsplit(url), urlsplit(API)
    if (parsed.scheme, parsed.netloc) != (
        base.scheme,
        base.netloc,
    ) or not parsed.path.startswith(base.path):
        raise WhoSourceError("WHO returned an unexpected pagination URL.")
    request = Request(
        url, headers={"Accept": "application/json", "User-Agent": "DiseaseWiki/1.0"}
    )
    for attempt in range(3):
        try:
            with urlopen(request, timeout=20) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
            if len(raw) > MAX_RESPONSE_BYTES:
                raise WhoSourceError(
                    "WHO returned an oversized page; no observations were imported."
                )
            result = json.loads(raw)
            if not isinstance(result, dict) or not isinstance(
                result.get("value"), list
            ):
                raise WhoSourceError(
                    "WHO returned an unsupported response format; no observations were imported."
                )
            return result
        except HTTPError as exc:
            if exc.code not in {429, 500, 502, 503, 504} or attempt == 2:
                raise WhoSourceError(
                    f"WHO returned HTTP {exc.code}. Please retry the download later."
                ) from exc
        except (URLError, OSError) as exc:
            if attempt == 2:
                raise WhoSourceError(
                    "WHO could not be reached. Check the server's internet connection and retry."
                ) from exc
        except (ValueError, UnicodeError) as exc:
            raise WhoSourceError(
                "WHO returned invalid JSON; no observations were imported."
            ) from exc
        time.sleep(attempt + 1)


def _rows(resource, order_by, parameters=None):
    """Follow nextLink, or use explicit ordered paging when it is absent."""
    parameters = dict(parameters or {})
    skip, url, seen_pages = 0, None, set()
    for _ in range(2000):
        if url is None:
            url = (
                API
                + resource
                + "?"
                + urlencode(
                    {
                        **parameters,
                        "$top": PAGE_SIZE,
                        "$skip": skip,
                        "$orderby": order_by,
                    }
                )
            )
        response = _request_json(url)
        rows = response["value"]
        if not rows:
            if response.get("@odata.nextLink"):
                raise WhoSourceError(
                    "WHO returned an empty page with more pages pending. Please retry."
                )
            return
        fingerprint = json.dumps(rows, sort_keys=True)
        # Keep only a digest so large response pages are not retained in memory.
        digest = sha256(fingerprint.encode()).hexdigest()
        if digest in seen_pages:
            raise WhoSourceError(
                "WHO repeated a page instead of advancing pagination. No observations were imported."
            )
        seen_pages.add(digest)
        if any(not isinstance(row, dict) for row in rows):
            raise WhoSourceError("WHO returned an invalid data row.")
        yield from rows
        skip += len(rows)
        if skip > MAX_ROWS:
            raise WhoSourceError(
                "This WHO indicator exceeds the import size limit. No observations were imported."
            )
        link = response.get("@odata.nextLink")
        url = urljoin(url, link) if isinstance(link, str) and link else None
        # Without nextLink, request the next offset even for a short page: the
        # service may impose a smaller page size than the one requested.
    raise WhoSourceError(
        "WHO pagination exceeded the import limit. No observations were imported."
    )


def search_indicators(query):
    """Return candidates for human review, never infer a disease association."""
    terms = query.casefold().split()
    matches = []
    for item in _rows("Indicator", "IndicatorCode"):
        code, name = item.get("IndicatorCode"), item.get("IndicatorName")
        if (
            isinstance(code, str)
            and isinstance(name, str)
            and all(term in f"{name} {code}".casefold() for term in terms)
        ):
            matches.append(
                {
                    "indicator_code": code,
                    "indicator_name": name,
                    "source_url": API + code,
                }
            )
    matches.sort(
        key=lambda item: (item["indicator_name"].casefold(), item["indicator_code"])
    )
    return {
        "items": matches[:30],
        "total": len(matches),
        "source": "WHO Global Health Observatory",
    }


def get_indicator(code):
    if not isinstance(code, str) or not re.fullmatch(CODE_PATTERN, code):
        raise ValueError("Enter a valid WHO indicator code.")
    result = _request_json(
        API + "Indicator?" + urlencode({"$filter": f"IndicatorCode eq '{code}'"})
    )
    for item in result["value"]:
        if item.get("IndicatorCode") == code and item.get("IndicatorName"):
            return {"indicator_code": code, "indicator_name": item["IndicatorName"]}
    raise ValueError(
        f"WHO does not list the indicator {code}. Select an indicator from the WHO search results."
    )


def _observation(row, indicator, downloaded_at):
    required = {
        "Id",
        "IndicatorCode",
        "SpatialDimType",
        "SpatialDim",
        "TimeDim",
        "NumericValue",
    }
    if (
        not required.issubset(row)
        or row["Id"] is None
        or row["IndicatorCode"] != indicator["indicator_code"]
    ):
        raise WhoSourceError(
            "WHO observation fields have changed or do not match the requested indicator."
        )
    try:
        year = float(row["TimeDim"])
        if not math.isfinite(year) or not year.is_integer() or not 1900 <= year <= 2100:
            return None
    except (TypeError, ValueError, OverflowError):
        return None
    if not row["SpatialDimType"] or not row["SpatialDim"]:
        return None
    # Keep all other source fields, including Dim1/2/3 and their Type fields,
    # time-period bounds, units and textual values. No population is averaged.
    observation = {
        "who_" + key: value
        for key, value in row.items()
        if key
        not in {
            "NumericValue",
            "Low",
            "High",
            "SpatialDimType",
            "SpatialDim",
            "TimeDim",
        }
    }
    if any(isinstance(value, (list, dict)) for value in observation.values()):
        raise WhoSourceError("WHO returned unsupported nested observation fields.")
    return {
        **observation,
        **indicator,
        "location_type": row["SpatialDimType"],
        "location": row["SpatialDim"],
        "year": int(year),
        "value": row["NumericValue"],
        "low": row.get("Low"),
        "high": row.get("High"),
        "comments": row.get("Comments"),
        "data_source": "WHO GHO OData API",
        "source_provider": "WHO_GHO",
        "source_observation_id": str(row["Id"]),
        "source_url": API + indicator["indicator_code"],
        "downloaded_at": downloaded_at,
    }


def download_observations(mapping):
    """Download every selected indicator completely before any DB writes."""
    mapping = mapping.copy()
    downloaded_at = datetime.now(timezone.utc).isoformat()
    observations, skipped, total = [], 0, 0
    for code in mapping.indicator_code.drop_duplicates():
        indicator = get_indicator(code)
        mapping.loc[mapping.indicator_code == code, "indicator_name"] = indicator[
            "indicator_name"
        ]
        seen_ids, count = set(), 0
        for row in _rows(code, "Id"):
            observation = _observation(row, indicator, downloaded_at)
            total += 1
            if observation is None:
                skipped += 1
                continue
            identity = observation["source_observation_id"]
            if identity in seen_ids:
                raise WhoSourceError(
                    "WHO returned repeated observation IDs across pages. Please retry."
                )
            seen_ids.add(identity)
            observations.append(observation)
            count += 1
        if not count:
            raise ValueError(
                f"WHO has no observations with a supported year and location for {code}. No data was imported."
            )
    frame = join_observations(pd.DataFrame(observations), mapping)
    frame.attrs.update(
        source="WHO Global Health Observatory",
        downloaded_at=downloaded_at,
        downloaded=total,
        skipped=skipped,
    )
    return frame


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--doid", help="Download the reviewed indicators for this exact disease DOID."
    )
    parser.add_argument(
        "--download-only",
        action="store_true",
        help="Save CSV without importing into MongoDB.",
    )
    parser.add_argument(
        "--output", type=Path, default=DATA / "who_live_observations.csv"
    )
    args = parser.parse_args()
    try:
        frame = download_observations(load_mappings(doid=args.doid))
        from ETL.import_mdb import prepare_records

        prepare_records(frame)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # Replace only after a complete, validated download.
        import tempfile

        with tempfile.NamedTemporaryFile(
            mode="w", dir=args.output.parent, suffix=".csv", delete=False
        ) as output:
            temporary = Path(output.name)
            try:
                frame.to_csv(output, index=False)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
        temporary.replace(args.output)
        print(
            f"Downloaded {frame.attrs['downloaded']:,} WHO rows; skipped {frame.attrs['skipped']:,} unsupported years/locations."
        )
        print(f"Saved {len(frame):,} disease-linked observations to {args.output}")
        if not args.download_only:
            import os
            from pymongo import MongoClient
            from ETL.import_mdb import import_observations

            uri = os.getenv("MONGODB_URI", "mongodb://127.0.0.1:27017")
            if not uri:
                raise ValueError("MONGODB_URI is empty.")
            with MongoClient(uri, serverSelectionTimeoutMS=2500) as client:
                col = client[os.getenv("MONGODB_DATABASE", "disease_wiki")][
                    os.getenv("MONGODB_COLLECTION", "observations")
                ]
                print(import_observations(frame, col))
    except (WhoSourceError, ValueError, FileNotFoundError) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    main()
