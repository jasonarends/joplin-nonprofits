from __future__ import annotations

from typing import Iterable, List, Dict, Tuple
from datetime import datetime

from sqlmodel import select

from nonprofits.db import make_engine, session_scope
from nonprofits.models import EtlRun, BundleManifest
from .deprecated.discovery_teos import BundleHint, canonize_months
from .deprecated.teos_discovery import discover_month_parts, BundlePart
from .download import download_with_cache, sha256_path
from .parse_990_header import iter_xml_members, parse_header
from .parse_990_details import parse_return_details
from .load_returns import (
    apply_return_details,
    region_allows,
    upsert_headers,
)


def record_etl_run_start() -> int:
    engine = make_engine()
    with session_scope(engine) as sx:
        run = EtlRun()
        sx.add(run)
        sx.flush()
        return run.id  # type: ignore[return-value]


def record_etl_run_finish(run_id: int, status: str, note: str | None = None) -> None:
    engine = make_engine()
    with session_scope(engine) as sx:
        run = sx.get(EtlRun, run_id)
        if not run:
            return
        run.status = status
        run.note = note
        run.finished_at = datetime.utcnow()
        sx.add(run)


def upsert_manifest(hints: Iterable[BundleHint]) -> List[Dict[str, object]]:
    engine = make_engine()
    created_or_existing: List[Dict[str, object]] = []
    with session_scope(engine) as sx:
        for h in hints:
            stmt = select(BundleManifest).where(
                (BundleManifest.year == h.year) & (BundleManifest.month == h.month)
            )
            existing = sx.exec(stmt).first()
            if existing:
                created_or_existing.append({
                    "id": existing.id,
                    "year": existing.year,
                    "month": existing.month,
                    "label": existing.label,
                    "processed": existing.processed,
                    "source_url": None,
                })
                continue

            row = BundleManifest(
                year=h.year,
                month=h.month,
                label=h.label,
                source_url=None,
            )
            sx.add(row)
            sx.flush()
            created_or_existing.append({
                "id": row.id,
                "year": row.year,
                "month": row.month,
                "label": row.label,
                "processed": row.processed,
                "source_url": None,
            })
    return created_or_existing


def plan_sync(year: int, months: Iterable[int]) -> List[Dict[str, object]]:
    hints = canonize_months(year, months)
    return upsert_manifest(hints)


def discover_and_update_manifest(year: int, months: Iterable[int], debug: bool = False) -> Tuple[List[Dict[str, object]], Dict[int, List[BundlePart]]]:
    """
    Discover all ZIP parts for the requested months for a given year.
    Returns:
      (manifest_rows, parts_by_month)
    """
    manifests = plan_sync(year, months)
    parts = discover_month_parts(year, months, debug=debug)
    return manifests, parts


def _mark_manifest_processed(year: int, month: int) -> None:
    engine = make_engine()
    with session_scope(engine) as sx:
        stmt = select(BundleManifest).where(
            (BundleManifest.year == year) & (BundleManifest.month == month)
        )
        row = sx.exec(stmt).first()
        if row:
            row.processed = True
            row.processed_at = datetime.utcnow()
            sx.add(row)


def process_bundles(year: int, parts_by_month: Dict[int, List[BundlePart]]) -> Tuple[int, int, int, int, List[str]]:
    files_downloaded = 0
    xml_scanned = 0
    region_kept = 0
    rows_upserted = 0
    problems: List[str] = []

    for month, parts in sorted(parts_by_month.items()):
        if not parts:
            problems.append(f"{year:04d}-{month:02d}: no ZIP parts found")
            continue

        month_ok = True

        for part in parts:
            try:
                local_path = download_with_cache(part.url, part.label)
                if local_path.exists() and local_path.stat().st_size > 0:
                    files_downloaded += 1
            except Exception as ex:
                problems.append(f"{part.label}: download failed - {ex}")
                month_ok = False
                continue

            try:
                sh = sha256_path(local_path)
            except Exception as ex:
                sh = None
                problems.append(f"{part.label}: sha256 failed - {ex}")

            headers_batch = []
            details_batch = []
            try:
                for name, xml_bytes in iter_xml_members(str(local_path)):
                    xml_scanned += 1
                    ph = parse_header(xml_bytes)
                    if ph is None:
                        continue
                    if not region_allows(ph):
                        continue
                    headers_batch.append(ph)
                    details = parse_return_details(xml_bytes, ph)
                    if details:
                        details_batch.append(details)
            except Exception as ex:
                problems.append(f"{part.label}: xml scan failed - {ex}")
                month_ok = False
                continue

            try:
                changed = upsert_headers(
                    headers_batch,
                    source_bundle=f"{part.label}.zip",
                    content_sha256=sh,
                    xml_url=None,
                )
                rows_upserted += changed
                region_kept += changed
                if details_batch:
                    apply_return_details(details_batch)
            except Exception as ex:
                problems.append(f"{part.label}: upsert failed - {ex}")
                month_ok = False
                continue

        if month_ok:
            _mark_manifest_processed(year, month)

    return files_downloaded, xml_scanned, region_kept, rows_upserted, problems
