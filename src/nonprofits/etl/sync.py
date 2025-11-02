from __future__ import annotations

from typing import Iterable, List, Dict
from datetime import datetime

from sqlmodel import select

from nonprofits.db import make_engine, session_scope
from nonprofits.models import EtlRun, BundleManifest
from nonprofits.etl.discovery_teos import BundleHint, canonize_months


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
    """
    Ensure BundleManifest rows exist for the requested months.
    Return plain dicts to avoid detached-instance surprises.
    """
    engine = make_engine()
    created_or_existing: List[Dict[str, object]] = []
    with session_scope(engine) as sx:
        for h in hints:
            stmt = select(BundleManifest).where(
                (BundleManifest.year == h.year) & (BundleManifest.month == h.month)
            )
            existing = sx.exec(stmt).first()
            if existing:
                if h.source_url and existing.source_url != h.source_url:
                    existing.source_url = h.source_url
                    sx.add(existing)
                created_or_existing.append(
                    {
                        "label": existing.label,
                        "processed": existing.processed,
                        "source_url": existing.source_url,
                        "year": existing.year,
                        "month": existing.month,
                    }
                )
                continue

            row = BundleManifest(
                year=h.year,
                month=h.month,
                label=h.label,
                source_url=h.source_url,
            )
            sx.add(row)
            sx.flush()
            created_or_existing.append(
                {
                    "label": row.label,
                    "processed": row.processed,
                    "source_url": row.source_url,
                    "year": row.year,
                    "month": row.month,
                }
            )
    return created_or_existing


def plan_sync(year: int, months: Iterable[int]) -> List[Dict[str, object]]:
    hints = canonize_months(year, months)
    return upsert_manifest(hints)