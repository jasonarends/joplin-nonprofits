from __future__ import annotations

"""
Download IRS TEOS XML bundles (990-series filings) without touching the database.

Responsibilities:
  * Discover bundle URLs for a given year.
  * Download missing ZIP archives into the local data cache.
  * Extract XML members into a structured directory for later parsing.
"""

import hashlib
import io
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Iterator, List, Optional

import httpx

from nonprofits.config import get_settings


TEOS_XML_ROOT = "https://apps.irs.gov/pub/epostcard/990/xml"


@dataclass(frozen=True)
class TeosBundle:
    year: int
    month: int
    suffix: str
    url: str

    @property
    def label(self) -> str:
        return f"{self.year:04d}_TEOS_XML_{self.month:02d}{self.suffix}"


class DownloadError(RuntimeError):
    """Raised when a bundle could not be downloaded."""


def discover_bundles(
    year: int,
    max_months: int = 12,
    suffixes: str = "ABC",
    client: Optional[httpx.Client] = None,
) -> List[TeosBundle]:
    """
    Probe the TEOS XML directory for available monthly ZIP bundles.
    Returns a list of TeosBundle entries (404s are ignored).
    """
    base = f"{TEOS_XML_ROOT}/{year}"
    bundles: List[TeosBundle] = []

    close_client = False
    if client is None:
        client = httpx.Client(timeout=20.0)
        close_client = True

    try:
        for month in range(1, max_months + 1):
            for suffix in suffixes:
                url = f"{base}/{year}_TEOS_XML_{month:02d}{suffix}.zip"
                try:
                    if _probe_url(client, url):
                        bundles.append(TeosBundle(year=year, month=month, suffix=suffix, url=url))
                except Exception:
                    continue
    finally:
        if close_client:
            client.close()

    return bundles


def _probe_url(client: httpx.Client, url: str) -> bool:
    try:
        resp = client.head(url, follow_redirects=True)
        if resp.status_code == 200:
            return True
        if resp.status_code == 404:
            return False
    except Exception:
        pass

    try:
        resp = client.get(url, headers={"Range": "bytes=0-0"}, follow_redirects=True)
        return resp.status_code in (200, 206)
    except Exception:
        return False


def _bundle_cache_dir() -> Path:
    root = get_settings().data_dir / "bundles" / "teos_xml"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _extraction_root() -> Path:
    root = get_settings().data_dir / "raw_xml" / "teos"
    root.mkdir(parents=True, exist_ok=True)
    return root


def download_bundle(bundle: TeosBundle, force: bool = False) -> Path:
    """
    Download the given bundle into the local cache.
    Returns the path to the cached ZIP file.
    """
    cache_dir = _bundle_cache_dir()
    target = cache_dir / f"{bundle.label}.zip"
    if target.exists() and not force:
        return target

    with httpx.stream("GET", bundle.url, timeout=180.0) as resp:
        resp.raise_for_status()
        with open(target, "wb") as fh:
            for chunk in resp.iter_bytes():
                fh.write(chunk)
    return target


def compute_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def extract_bundle(zip_path: Path, overwrite: bool = False) -> Path:
    """
    Extract all XML members into the raw XML directory.
    Returns the directory that contains the extracted files.
    """
    if not zip_path.exists():
        raise FileNotFoundError(zip_path)

    # Determine output path: raw_xml/teos/{bundle_label}/
    label = zip_path.stem
    out_root = _extraction_root() / label
    if out_root.exists() and not overwrite:
        return out_root

    out_root.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            if member.is_dir() or not member.filename.lower().endswith(".xml"):
                continue
            # Preserve the filename as provided (usually the Object ID)
            target = out_root / Path(member.filename).name
            if target.exists() and not overwrite:
                continue
            data = zf.read(member)
            target.write_bytes(data)
    return out_root


def fetch_year(
    year: int,
    max_months: int = 12,
    suffixes: str = "ABC",
    force_download: bool = False,
    overwrite_extract: bool = False,
) -> List[dict]:
    """
    High-level helper: discover all bundles for a year, download new archives, and extract XML.
    Returns a summary for each processed bundle.
    """
    bundles = discover_bundles(year=year, max_months=max_months, suffixes=suffixes)
    summaries: List[dict] = []
    for bundle in bundles:
        try:
            zip_path = download_bundle(bundle, force=force_download)
        except Exception as exc:
            summaries.append({
                "label": bundle.label,
                "status": "download_failed",
                "error": str(exc),
            })
            continue

        try:
            extract_dir = extract_bundle(zip_path, overwrite=overwrite_extract)
            sha = compute_sha256(zip_path)
            summaries.append({
                "label": bundle.label,
                "status": "ok",
                "zip_path": str(zip_path),
                "extract_dir": str(extract_dir),
                "sha256": sha,
                "file_count": sum(1 for _ in extract_dir.glob("*.xml")),
                "downloaded_at": datetime.utcnow().isoformat(),
            })
        except Exception as exc:
            summaries.append({
                "label": bundle.label,
                "status": "extract_failed",
                "zip_path": str(zip_path),
                "error": str(exc),
            })
    return summaries
