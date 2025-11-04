from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional, List, Dict

import httpx
from sqlmodel import Field, SQLModel, Session, select

from nonprofits.db import make_engine, session_scope


BMF_DEFAULT_URL = "https://www.irs.gov/pub/irs-soi/eo_mo.csv"


class OrganizationBMF(SQLModel, table=True):
    """
    Minimal org record from EO BMF (Missouri slice).
    Table is created on-the-fly so you can test without Alembic.
    """
    __tablename__ = "organization_bmf"

    id: Optional[int] = Field(default=None, primary_key=True)

    # Core identity
    ein: str = Field(index=True, description="Employer Identification Number")
    name: Optional[str] = Field(default=None, index=True)

    # Postal
    street: Optional[str] = Field(default=None)
    city: Optional[str] = Field(default=None, index=True)
    state: Optional[str] = Field(default=None, index=True)
    zip: Optional[str] = Field(default=None, index=True)
    county: Optional[str] = Field(default=None, index=True)

    # IRS metadata (selected)
    subsection_cd: Optional[str] = Field(default=None, index=True)
    classification_cd: Optional[str] = Field(default=None, index=True)
    affiliation_cd: Optional[str] = Field(default=None)
    ruling_yr: Optional[int] = Field(default=None, index=True)
    exempt_status_cd: Optional[str] = Field(default=None, index=True)
    ntee_cd: Optional[str] = Field(default=None, index=True)

    # Provenance
    bmf_source_url: Optional[str] = Field(default=None)
    bmf_file_date: Optional[str] = Field(default=None, description="as published in file (if present)")
    ingested_at: datetime = Field(default_factory=datetime.utcnow)

    # Raw row for future reconciliation
    raw_json: Optional[str] = Field(default=None)


def _fetch_bytes(url_or_path: str) -> bytes:
    if url_or_path.startswith(("http://", "https://")):
        with httpx.Client(timeout=60) as cx:
            r = cx.get(url_or_path, follow_redirects=True)
            r.raise_for_status()
            return r.content
    return Path(url_or_path).read_bytes()


def _norm_zip(z: str | None) -> str | None:
    if not z:
        return None
    z = z.strip()
    if len(z) >= 5 and z[:5].isdigit():
        return z[:5]
    return z


def _ci(s: Optional[str]) -> Optional[str]:
    return s.upper().strip() if s else s


def _int_or_none(s: Optional[str]) -> Optional[int]:
    try:
        return int(s) if (s is not None and s.strip() != "") else None
    except Exception:
        return None


def _upsert_org(session: Session, row: Dict[str, str], source_url: str) -> None:
    """
    Upsert a BMF row into organization_bmf.
    """
    ein = (row.get("EIN") or row.get("ein") or "").strip()
    if not ein:
        return

    stmt = select(OrganizationBMF).where(OrganizationBMF.ein == ein)
    existing = session.exec(stmt).first()

    data = OrganizationBMF(
        ein=ein,
        name=row.get("NAME") or row.get("NAME1") or row.get("NAME_EO") or row.get("NAME ", ""),
        street=row.get("STREET") or row.get("ADDRESS") or row.get("ADDRESS1"),
        city=_ci(row.get("CITY")),
        state=_ci(row.get("STATE")),
        zip=_norm_zip(row.get("ZIP") or row.get("ZIPCODE")),
        county=_ci(row.get("COUNTY") or row.get("COUNTYNAME")),
        subsection_cd=row.get("SUBSECTION"),
        classification_cd=row.get("CLASSIFICATION"),
        affiliation_cd=row.get("AFFILIATION"),
        ruling_yr=_int_or_none(row.get("RULING")),
        exempt_status_cd=row.get("STATUS"),
        ntee_cd=(row.get("NTEECD") or row.get("NTEE") or row.get("NTEE1")),
        bmf_source_url=source_url,
        bmf_file_date=row.get("FNDNCD") or row.get("BMFDATE") or row.get("BMFDATE_YYYYMM"),
        raw_json=json.dumps(row, ensure_ascii=False),
    )

    if existing:
        for field in [
            "name", "street", "city", "state", "zip", "county",
            "subsection_cd", "classification_cd", "affiliation_cd",
            "ruling_yr", "exempt_status_cd", "ntee_cd",
            "bmf_source_url", "bmf_file_date", "raw_json",
        ]:
            setattr(existing, field, getattr(data, field))
    else:
        session.add(data)


def seed_bmf(
    source: str,
    allow_zips: list[str] | None = None,
    allow_cities: list[str] | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """
    Load EO BMF (MO) into organization_bmf, filtered by zip/city if provided.
    Creates the table if missing (no Alembic required for testing).
    """
    engine = make_engine()
    SQLModel.metadata.create_all(engine)

    raw = _fetch_bytes(source)
    text = raw.decode("utf-8", errors="replace")
    rdr = csv.DictReader(io.StringIO(text))

    zset = {z.strip() for z in (allow_zips or []) if z.strip()}
    cset = {c.upper().strip() for c in (allow_cities or []) if c.strip()}

    inserted = 0
    updated = 0
    seen = 0

    with session_scope(engine) as sx:
        for row in rdr:
            seen += 1
            z = _norm_zip(row.get("ZIP") or row.get("ZIPCODE"))
            c = _ci(row.get("CITY"))
            if zset and (z not in zset):
                continue
            if cset and (c not in cset):
                continue

            if dry_run:
                continue

            before = sx.exec(
                select(OrganizationBMF).where(
                    OrganizationBMF.ein == (row.get("EIN") or "").strip()
                )
            ).first()
            _upsert_org(sx, row, source_url=source)
            after = sx.exec(
                select(OrganizationBMF).where(
                    OrganizationBMF.ein == (row.get("EIN") or "").strip()
                )
            ).first()
            if before is None and after is not None:
                inserted += 1
            elif before is not None:
                updated += 1

    return {"seen": seen, "inserted": inserted, "updated": updated}


def main(argv: Optional[Iterable[str]] = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="seed-bmf", description="Seed EO BMF (Missouri) into organization_bmf")
    ap.add_argument("--source", default=BMF_DEFAULT_URL, help="URL or local path to eo_mo.csv")
    ap.add_argument("--zip-allow", default="", help="comma-separated ZIPs to include (filter)")
    ap.add_argument("--city-allow", default="", help="comma-separated cities to include (filter)")
    ap.add_argument("--dry-run", action="store_true", help="parse and filter only; no DB writes")
    args = ap.parse_args(list(argv) if argv is not None else None)

    allow_zips = [z.strip() for z in args.zip_allow.split(",") if z.strip()]
    allow_cities = [c.strip() for c in args.city_allow.split(",") if c.strip()]

    res = seed_bmf(
        source=args.source,
        allow_zips=allow_zips or None,
        allow_cities=allow_cities or None,
        dry_run=args.dry_run,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
