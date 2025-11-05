from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List, Iterable

import httpx
from sqlalchemy import delete, text
from sqlalchemy.engine import Engine
from sqlmodel import Field, SQLModel, select

from nonprofits.db import make_engine, session_scope
from .people import get_or_create_person
from nonprofits.models import Irs990NPerson


EPOSTCARD_URL = "https://apps.irs.gov/pub/epostcard/data-download-epostcard.zip"


class Irs990N(SQLModel, table=True):
    """
    990-N e-Postcard record (headerless, pipe-delimited source).
    Table is created on-the-fly; we also auto-add missing columns on SQLite.
    """
    __tablename__ = "irs_990n_filing"
    __table_args__ = {"extend_existing": True}

    id: Optional[int] = Field(default=None, primary_key=True)

    ein: Optional[str] = Field(default=None, index=True)
    org_name: Optional[str] = Field(default=None, index=True)

    # First (US) address block
    city: Optional[str] = Field(default=None, index=True)
    state: Optional[str] = Field(default=None, index=True)
    zip: Optional[str] = Field(default=None, index=True)

    tax_year: Optional[int] = Field(default=None, index=True)
    fy_start: Optional[str] = Field(default=None, index=True)
    fy_end: Optional[str] = Field(default=None, index=True)

    website_or_email: Optional[str] = Field(default=None)
    officer_name: Optional[str] = Field(default=None)

    source_url: Optional[str] = Field(default=None)
    ingested_at: datetime = Field(default_factory=datetime.utcnow)

    raw_json: Optional[str] = Field(default=None)


# ------------------------- fetch / zip helpers -----------------------------

def _fetch_bytes(url_or_path: str) -> bytes:
    if url_or_path.startswith(("http://", "https://")):
        with httpx.Client(timeout=180) as cx:
            r = cx.get(url_or_path, follow_redirects=True)
            r.raise_for_status()
            return r.content
    return Path(url_or_path).read_bytes()


def _open_first_member(zbytes: bytes) -> tuple[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
        names = zf.namelist()
        preferred = None
        for ext in (".txt", ".csv", ".TXT", ".CSV"):
            for n in names:
                if n.endswith(ext):
                    preferred = n
                    break
            if preferred:
                break
        if not preferred and names:
            preferred = names[0]
        if not preferred:
            raise RuntimeError("Zip had no members")
        return preferred, zf.read(preferred)


# ------------------------------ parsing ------------------------------------

def _norm_zip(s: Optional[str]) -> Optional[str]:
    if not s:
        return None
    s = s.strip()
    if len(s) >= 5 and s[:5].isdigit():
        return s[:5]
    return s


def _ci(s: Optional[str]) -> Optional[str]:
    return s.upper().strip() if s else s


def _to_int(s: Optional[str]) -> Optional[int]:
    try:
        return int(s) if s and s.strip() else None
    except Exception:
        return None


# Headerless, pipe-delimited layout (observed):
# 0 EIN | 1 TAX_YEAR | 2 ORG_NAME | 3 TERM_FLAG | 4 AMEND_FLAG |
# 5 FY_START | 6 FY_END | 7 WEBSITE_OR_EMAIL | 8 OFFICER_NAME |
# 9 US_ADDR1 | 10 US_ADDR2 | 11 US_CITY | 12 BLANK | 13 US_STATE | 14 US_ZIP | 15 US_COUNTRY | ...
def _parse_row_cols(cols: List[str]) -> Dict[str, Any]:
    padded = cols + [""] * (16 - len(cols)) if len(cols) < 16 else cols
    return {
        "ein": (padded[0] or "").strip(),
        "tax_year": _to_int(padded[1]),
        "org_name": (padded[2] or "").strip() or None,
        "fy_start": (padded[5] or "").strip() or None,
        "fy_end": (padded[6] or "").strip() or None,
        "website_or_email": (padded[7] or "").strip() or None,
        "officer_name": (padded[8] or "").strip() or None,
        "city": _ci(padded[11] or ""),
        "state": _ci(padded[13] or ""),
        "zip": _norm_zip(padded[14] if len(padded) > 14 else None),
    }


# -------------------------- SQLite auto-migration --------------------------

_REQUIRED_COLS: Dict[str, str] = {
    # name -> SQLite type
    "ein": "TEXT",
    "org_name": "TEXT",
    "city": "TEXT",
    "state": "TEXT",
    "zip": "TEXT",
    "tax_year": "INTEGER",
    "fy_start": "TEXT",
    "fy_end": "TEXT",
    "website_or_email": "TEXT",
    "officer_name": "TEXT",
    "source_url": "TEXT",
    "ingested_at": "TEXT",
    "raw_json": "TEXT",
}

def _ensure_sqlite_columns(engine: Engine, table: str = "irs_990n_filing") -> None:
    """Add any missing columns on SQLite so SELECT/UPSERTs don't crash across versions."""
    if engine.dialect.name != "sqlite":
        return
    with engine.connect() as conn:
        cols = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        existing = {row[1] for row in cols}  # row[1] = column name
        missing = [c for c in _REQUIRED_COLS.keys() if c not in existing]
        for col in missing:
            coltype = _REQUIRED_COLS[col]
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {coltype}"))
        conn.commit()


# ------------------------------- filters -----------------------------------

def _match_filters(
    rec: Dict[str, Any],
    allow_zips: set[str],
    allow_zip_prefixes: set[str],
    allow_cities: set[str],
    allow_states: set[str],
) -> bool:
    """
    Return True if record matches all provided allowlists.
    Any empty allowlist is ignored (i.e., not restrictive).
    """
    z = rec.get("zip")
    c = rec.get("city")
    s = rec.get("state")

    if allow_zips and (z not in allow_zips):
        return False
    if allow_zip_prefixes and (not (z and any(z.startswith(p) for p in allow_zip_prefixes))):
        return False
    if allow_cities and (c not in allow_cities):
        return False
    if allow_states and (s not in allow_states):
        return False
    return True


# ------------------------------- loader ------------------------------------

def load_990n(
    source: str,
    dry_run: bool = False,
    peek: int = 0,
    zip_allow: Iterable[str] | None = None,
    zip_prefix_allow: Iterable[str] | None = None,
    city_allow: Iterable[str] | None = None,
    state_allow: Iterable[str] | None = None,
) -> Dict[str, Any]:
    """
    Load e-Postcard bulk into irs_990n_filing with optional geographic filters.
    Filters are case-insensitive for city/state and 5-digit for ZIP.
    """
    engine = make_engine()
    SQLModel.metadata.create_all(engine)
    _ensure_sqlite_columns(engine)

    # Normalize filters
    zset = {z.strip() for z in (zip_allow or []) if z.strip()}
    zpset = {p.strip() for p in (zip_prefix_allow or []) if p.strip()}
    cset = {_ci(c) for c in (city_allow or []) if c.strip()}
    sset = {_ci(s) for s in (state_allow or []) if s.strip()}

    zbytes = _fetch_bytes(source)
    member_name, member_bytes = _open_first_member(zbytes)
    text = member_bytes.decode("utf-8", errors="replace")
    rows = text.splitlines()

    stats = {
        "member": member_name,
        "assumed_delimiter": "|",
        "rows_seen": 0,
        "rows_with_ein": 0,
        "rows_matched_filters": 0,
        "inserted": 0,
        "updated": 0,
        "dry_run": dry_run,
        "filters": {
            "zip_allow": sorted(zset),
            "zip_prefix_allow": sorted(zpset),
            "city_allow": sorted(cset),
            "state_allow": sorted(sset),
        },
    }

    if peek:
        sample = []
        for i, line in enumerate(rows[:peek]):
            cols = line.split("|")
            sample.append({"i": i, "cols": cols})
        return {"member": member_name, "peek": sample}

    with session_scope(engine) as sx:
        for line in rows:
            if not line:
                continue
            stats["rows_seen"] += 1
            cols = line.split("|")
            rec = _parse_row_cols(cols)

            ein = (rec["ein"] or "").strip()
            if not ein:
                continue
            stats["rows_with_ein"] += 1

            # Apply filters
            if not _match_filters(rec, zset, zpset, cset, sset):
                continue
            stats["rows_matched_filters"] += 1

            # Upsert by (ein, tax_year, fy_end)
            stmt = select(Irs990N).where(
                Irs990N.ein == ein,
                Irs990N.tax_year == rec["tax_year"],
                Irs990N.fy_end == rec["fy_end"],
            )
            existing = sx.exec(stmt).first()

            data = Irs990N(
                ein=ein,
                org_name=rec["org_name"],
                city=rec["city"],
                state=rec["state"],
                zip=rec["zip"],
                tax_year=rec["tax_year"],
                fy_start=rec["fy_start"],
                fy_end=rec["fy_end"],
                website_or_email=rec["website_or_email"],
                officer_name=rec["officer_name"],
                source_url=source,
                raw_json=json.dumps({"cols": cols}, ensure_ascii=False),
            )

            if dry_run:
                continue

            filing = existing

            if existing:
                for fld in [
                    "org_name", "city", "state", "zip",
                    "fy_start", "website_or_email", "officer_name",
                    "raw_json", "source_url",
                ]:
                    setattr(existing, fld, getattr(data, fld))
                stats["updated"] += 1
            else:
                sx.add(data)
                sx.flush()
                filing = data
                stats["inserted"] += 1

            if filing is None:
                filing = existing or data

            if filing.id is None:
                sx.flush()

            sx.exec(delete(Irs990NPerson).where(Irs990NPerson.filing_id == filing.id))
            officer_name = (rec.get("officer_name") or "").strip()
            if officer_name:
                person = get_or_create_person(sx, officer_name)
                sx.add(Irs990NPerson(
                    filing_id=filing.id,
                    person_id=person.id,
                    role="Principal Officer",
                ))

    return stats


def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    ap = argparse.ArgumentParser(
        prog="load-990n",
        description="Load e-Postcard (990-N) bulk (headerless, pipe-delimited) with optional geo filters",
    )
    ap.add_argument("--source", default=EPOSTCARD_URL, help="URL or local path to data-download-epostcard.zip")
    ap.add_argument("--dry-run", action="store_true", help="parse/filter only; no DB writes")
    ap.add_argument("--peek", type=int, default=0, help="print the first N parsed rows and exit")

    ap.add_argument("--zip-allow", default="", help="comma-separated ZIPs to include (5-digit)")
    ap.add_argument("--zip-prefix-allow", default="", help="comma-separated ZIP prefixes to include (e.g., 648)")
    ap.add_argument("--city-allow", default="", help="comma-separated cities to include (case-insensitive)")
    ap.add_argument("--state-allow", default="", help="comma-separated states to include (e.g., MO,KS)")

    args = ap.parse_args(argv)

    def _split(s: str) -> List[str]:
        return [p.strip() for p in s.split(",") if p.strip()]

    res = load_990n(
        source=args.source,
        dry_run=args.dry_run,
        peek=args.peek,
        zip_allow=_split(args.zip_allow),
        zip_prefix_allow=_split(args.zip_prefix_allow),
        city_allow=_split(args.city_allow),
        state_allow=_split(args.state_allow),
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
