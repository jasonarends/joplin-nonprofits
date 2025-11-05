from __future__ import annotations

"""
990-N e-Postcard bulk downloader.

Downloads the single ZIP archive published by the IRS and extracts the text file
for downstream parsing. No database writes occur in this module.
"""

import io
import zipfile
from pathlib import Path
from typing import Optional

import httpx

from nonprofits.config import get_settings


EPOSTCARD_URL = "https://apps.irs.gov/pub/epostcard/data-download-epostcard.zip"


def _bundle_dir() -> Path:
    root = get_settings().data_dir / "bundles" / "epostcard"
    root.mkdir(parents=True, exist_ok=True)
    return root


def _extract_dir() -> Path:
    root = get_settings().data_dir / "raw_epostcard"
    root.mkdir(parents=True, exist_ok=True)
    return root


def download_epostcard(url: str = EPOSTCARD_URL, force: bool = False) -> Path:
    """
    Download the 990-N bulk ZIP archive to the local cache.
    """
    bundle_dir = _bundle_dir()
    target = bundle_dir / Path(url).name
    if target.exists() and not force:
        return target

    with httpx.stream("GET", url, timeout=180.0) as resp:
        resp.raise_for_status()
        with open(target, "wb") as fh:
            for chunk in resp.iter_bytes():
                fh.write(chunk)
    return target


def extract_epostcard(zip_path: Path, force: bool = False) -> Path:
    """
    Extract the first text member from the ZIP file into the raw_epostcard directory.
    Returns the path to the extracted text file.
    """
    if not zip_path.exists():
        raise FileNotFoundError(zip_path)

    extract_dir = _extract_dir()
    with zipfile.ZipFile(zip_path) as zf:
        member_name: Optional[str] = None
        for name in zf.namelist():
            if name.lower().endswith(".txt") or name.lower().endswith(".csv"):
                member_name = name
                break
        if member_name is None and zf.namelist():
            member_name = zf.namelist()[0]
        if member_name is None:
            raise RuntimeError("990-N ZIP archive contained no files")

        target = extract_dir / Path(member_name).name
        if target.exists() and not force:
            return target
        data = zf.read(member_name)
        target.write_bytes(data)
        return target


def fetch_epostcard(url: str = EPOSTCARD_URL, force: bool = False, force_extract: bool = False) -> dict:
    """
    Convenience helper: download the ZIP (if needed) and extract the text file.
    Returns a summary dictionary.
    """
    zip_path = download_epostcard(url=url, force=force)
    text_path = extract_epostcard(zip_path, force=force_extract)
    return {
        "zip_path": str(zip_path),
        "text_path": str(text_path),
    }
