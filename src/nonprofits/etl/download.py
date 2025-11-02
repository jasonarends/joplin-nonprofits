from __future__ import annotations

from pathlib import Path
from typing import Optional
import hashlib

import httpx

from nonprofits.config import get_settings


def _bundle_dir() -> Path:
    p = get_settings().data_dir / "bundles"
    p.mkdir(parents=True, exist_ok=True)
    return p


def download_with_cache(url: str, label: str) -> Path:
    """
    Download a ZIP to data/bundles/{label}.zip if missing.
    Returns the local path either way.
    """
    target = _bundle_dir() / f"{label}.zip"
    if target.exists() and target.stat().st_size > 0:
        return target

    with httpx.stream("GET", url, timeout=120) as r:
        r.raise_for_status()
        with open(target, "wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    return target


def sha256_path(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()
