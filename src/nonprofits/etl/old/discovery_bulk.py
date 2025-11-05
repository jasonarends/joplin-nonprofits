"""
discovery_bulk.py (hardened)

- Reads the TEOS bulk hub (for 990-N ZIP) and the 990 Series root (for per-year pages).
- Optionally crawls each year page to list bundles (ZIPs) and index CSVs.
- Handles transient IRS slowness via retries + backoff.
- Never crashes the whole run on a single bad year page; it logs and continues.

CLI:
  poetry run python -m nonprofits.etl.discovery_bulk --years
  poetry run python -m nonprofits.etl.discovery_bulk --crawl-years
  poetry run python -m nonprofits.etl.discovery_bulk --crawl-years --since 2022 --timeout 20 --retries 4 --debug
  poetry run python -m nonprofits.etl.discovery_bulk --only-years 2024,2023 --crawl-years --json
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from enum import Enum
from typing import Iterable, List, Optional, Dict, Any, Tuple, Sequence
import argparse
import json
import re
import time
import random
from urllib.parse import urljoin, urlparse

import httpx


BULK_HUB = (
    "https://www.irs.gov/charities-non-profits/"
    "tax-exempt-organization-search-bulk-data-downloads"
)
FORM990_SERIES_ROOT = "https://www.irs.gov/charities-non-profits/form-990-series-downloads"

# --- Regexes ---------------------------------------------------------------

ROOT_YEAR_LINK_RE = re.compile(
    r'href=["\'](?P<href>/charities-non-profits/form-990-series-downloads-(?P<year>\d{4}))["\']',
    re.IGNORECASE,
)

EPOSTCARD_RE = re.compile(
    r'href=["\'](?P<href>https?://apps\.irs\.gov/[^"\']*data-download-epostcard\.zip)["\']',
    re.IGNORECASE,
)

CSV_LINK_RE = re.compile(
    r'href=["\'](?P<href>https?://[^"\']+\.csv)["\']',
    re.IGNORECASE,
)
ZIP_LINK_RE = re.compile(
    r'href=["\'](?P<href>https?://[^"\']+\.zip)["\']',
    re.IGNORECASE,
)

ALLOWED_HOSTS = {"www.irs.gov", "irs.gov", "apps.irs.gov"}


class ArtifactKind(str, Enum):
    YEAR_PAGE = "year_page"
    EPOSTCARD = "990n_epostcard"
    INDEX_CSV = "index_csv"
    BUNDLE_ZIP = "bundle_zip"


@dataclass(frozen=True)
class Artifact:
    kind: ArtifactKind
    url: str
    label: str
    year: Optional[int] = None


# --- HTTP helpers ----------------------------------------------------------

def _allowed(url: str) -> bool:
    try:
        host = urlparse(url).netloc.lower()
    except Exception:
        return False
    host = host[4:] if host.startswith("www.") else host
    return (host in ALLOWED_HOSTS) or (f"www.{host}" in ALLOWED_HOSTS)


def _fetch(
    url: str,
    timeout: float = 20.0,
    retries: int = 3,
    backoff_base: float = 0.75,
    backoff_cap: float = 5.0,
    debug: bool = False,
) -> str:
    """
    GET text with basic retries + jittered exponential backoff.
    Raises last exception if all attempts fail.
    """
    last_exc: Optional[Exception] = None
    for attempt in range(1, retries + 2):  # attempts = retries+1
        try:
            if debug:
                print(f"[debug] GET {url} (attempt {attempt}/{retries+1}, timeout={timeout}s)")
            with httpx.Client(timeout=timeout, headers={"User-Agent": "joplin-nonprofits/0.3"}) as cx:
                r = cx.get(url, follow_redirects=True)
                r.raise_for_status()
                return r.text
        except Exception as exc:
            last_exc = exc
            if attempt <= retries:
                # jittered backoff
                sleep_s = min(backoff_cap, backoff_base * (2 ** (attempt - 1))) * (1 + 0.25 * random.random())
                if debug:
                    print(f"[debug]   -> error: {exc.__class__.__name__}: {exc}; retrying in {sleep_s:.2f}s")
                time.sleep(sleep_s)
            else:
                if debug:
                    print(f"[debug]   -> giving up after {attempt} attempts")
    assert last_exc is not None
    raise last_exc


# --- Discovery primitives --------------------------------------------------

def _dedupe(arts: Iterable[Artifact]) -> List[Artifact]:
    seen: set[tuple[str, str]] = set()
    out: List[Artifact] = []
    for a in arts:
        key = (a.kind, a.url)
        if key in seen:
            continue
        seen.add(key)
        out.append(a)
    return out


def _abs(base: str, href: str) -> str:
    return urljoin(base, href)


def _discover_epostcard_from_hub(timeout: float, retries: int, debug: bool) -> List[Artifact]:
    html = _fetch(BULK_HUB, timeout=timeout, retries=retries, debug=debug)
    arts: List[Artifact] = []
    m = EPOSTCARD_RE.search(html)
    if m:
        url = m.group("href")
        if _allowed(url):
            arts.append(Artifact(kind=ArtifactKind.EPOSTCARD, url=url, label="990n_epostcard_latest"))
            if debug:
                print(f"[debug] epostcard: {url}")
    return arts


def _discover_year_pages_from_root(timeout: float, retries: int, debug: bool) -> List[Artifact]:
    html = _fetch(FORM990_SERIES_ROOT, timeout=timeout, retries=retries, debug=debug)
    arts: List[Artifact] = [Artifact(kind=ArtifactKind.YEAR_PAGE, url=FORM990_SERIES_ROOT, label="form990_root")]

    for m in ROOT_YEAR_LINK_RE.finditer(html):
        href = m.group("href")
        year_str = m.group("year")
        try:
            year = int(year_str)
        except Exception:
            year = None
        url = _abs(FORM990_SERIES_ROOT, href)
        if _allowed(url):
            arts.append(Artifact(kind=ArtifactKind.YEAR_PAGE, url=url, label=f"form990_year_{year_str}", year=year))
            if debug:
                print(f"[debug] year page: {year} -> {url}")

    return _dedupe(arts)


def _enrich_year_page(
    year_page_url: str,
    year: Optional[int],
    timeout: float,
    retries: int,
    debug: bool,
) -> Tuple[List[Artifact], List[Artifact]]:
    """
    Returns (csvs, zips). On timeout or HTTP error, returns ([], []) and logs in debug.
    """
    try:
        html = _fetch(year_page_url, timeout=timeout, retries=retries, debug=debug)
    except Exception as exc:
        if debug:
            print(f"[debug] year page fetch failed for {year_page_url}: {exc.__class__.__name__}: {exc}")
        return ([], [])

    csvs: List[Artifact] = []
    zips: List[Artifact] = []

    for m in CSV_LINK_RE.finditer(html):
        url = m.group("href")
        if not _allowed(url):
            continue
        path = urlparse(url).path.lower()
        keep = ("form-990" in path) or ("index" in path) or (year is not None and str(year) in path)
        if keep:
            csvs.append(Artifact(kind=ArtifactKind.INDEX_CSV, url=url, label=f"index_csv_{year or 'unknown'}", year=year))
            if debug:
                print(f"[debug] index csv: {url}")

    for m in ZIP_LINK_RE.finditer(html):
        url = m.group("href")
        if not _allowed(url):
            continue
        path = urlparse(url).path.lower()
        keep = ("apps.irs.gov" in url.lower()) or ("form-990" in path) or (year is not None and str(year) in path)
        if keep:
            zips.append(Artifact(kind=ArtifactKind.BUNDLE_ZIP, url=url, label=f"bundle_{year or 'unknown'}", year=year))
            if debug:
                print(f"[debug] bundle zip: {url}")

    return (_dedupe(csvs), _dedupe(zips))


# --- Orchestrator ----------------------------------------------------------

def discover_all(
    crawl_years: bool = False,
    since: Optional[int] = None,
    only_years: Optional[Sequence[int]] = None,
    timeout: float = 20.0,
    retries: int = 3,
    debug: bool = False,
) -> Dict[str, Any]:
    """
    Build a manifest. If crawl_years=True, descend into each year page with
    fail-soft behavior on timeouts.
    """
    artifacts: List[Artifact] = []
    artifacts.extend(_discover_epostcard_from_hub(timeout=timeout, retries=retries, debug=debug))
    year_pages = _discover_year_pages_from_root(timeout=timeout, retries=retries, debug=debug)
    artifacts.extend(year_pages)

    if crawl_years:
        whitelist = set(only_years or [])
        for a in year_pages:
            if a.label == "form990_root":
                continue
            if only_years and (a.year not in whitelist):
                continue
            if (since is not None) and (a.year is not None) and (a.year < since):
                continue

            csvs, zips = _enrich_year_page(
                a.url, a.year, timeout=timeout, retries=retries, debug=debug
            )
            artifacts.extend(csvs)
            artifacts.extend(zips)

    artifacts = _dedupe(artifacts)
    return {
        "sources": {"bulk_hub": BULK_HUB, "series_root": FORM990_SERIES_ROOT},
        "params": {"crawl_years": crawl_years, "since": since, "only_years": list(only_years or []),
                   "timeout": timeout, "retries": retries},
        "count": len(artifacts),
        "discovered": [asdict(a) for a in artifacts],
    }


# --- CLI -------------------------------------------------------------------

def _parse_only_years(s: Optional[str]) -> Optional[List[int]]:
    if not s:
        return None
    out: List[int] = []
    for part in s.split(","):
        part = part.strip()
        if not part:
            continue
        out.append(int(part))
    return out


def main(argv: Optional[Iterable[str]] = None) -> int:
    ap = argparse.ArgumentParser(prog="discovery-bulk")
    ap.add_argument("--json", action="store_true", help="emit compact JSON")
    ap.add_argument("--years", action="store_true", help="list year pages only")
    ap.add_argument("--crawl-years", action="store_true", help="crawl each year page")
    ap.add_argument("--since", type=int, default=None, help="only crawl years >= THIS")
    ap.add_argument("--only-years", type=str, default=None, help="comma-separated years to crawl, e.g. 2024,2023")
    ap.add_argument("--timeout", type=float, default=20.0, help="per-request timeout seconds")
    ap.add_argument("--retries", type=int, default=3, help="retries per request on timeout/errors")
    ap.add_argument("--debug", action="store_true", help="debug logging")
    args = ap.parse_args(list(argv) if argv is not None else None)

    manifest = discover_all(
        crawl_years=args.crawl_years,
        since=args.since,
        only_years=_parse_only_years(args.only_years),
        timeout=args.timeout,
        retries=args.retries,
        debug=args.debug,
    )

    if args.years:
        for row in manifest["discovered"]:
            if row["kind"] == ArtifactKind.YEAR_PAGE.value:
                yr = row.get("year")
                ytxt = f"{yr}" if yr is not None else "root"
                print(f"{ytxt}\t{row['url']}")
        return 0

    if args.json:
        print(json.dumps(manifest, separators=(",", ":")))
    else:
        print(json.dumps(manifest, indent=2, sort_keys=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
