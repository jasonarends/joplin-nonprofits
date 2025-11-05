from __future__ import annotations

"""
Load the IRS Form 990 PDF index CSV ("RAAS" index) for a given year,
filter to local orgs using the EO-BMF table, and upsert into irs_990_index.

- Auto-discovers the latest index CSV for the year from the irs-tege downloads
  listing, but you can override with --index-url.
- Joins to BMF to restrict to your geography (ZIP / city / state).
- Creates irs_990_index on the fly and adds missing columns on SQLite.
"""

import csv
import io
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional, Dict, Any, List, Tuple

import httpx
from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlmodel import Field, SQLModel, Session, select

from nonprofits.db import make_engine, session_scope


# ---- Models -----------------------------------------------------------------

class Irs990Index(SQLModel, table=True):
    """
    Minimal index of Form 990 returns (from the yearly RAAS CSV).

    We key on (ein, tax_period_end, form_type, src_year) to be robust across
    re-issues. Keep strings for dates as published; you can normalize later.
    """
    __tablename__ = "irs_990_index"

    id: Optional[int] = Field(default=None, primary_key=True)

    # Key fields
    ein: str = Field(index=True)
    src_year: int = Field(index=True)          # year of the index file (e.g., 2024)
    form_type: Optional[str] = Field(default=None, index=True)
    tax_period_end: Optional[str] = Field(default=None, index=True)  # e.g., 2023-12-31

    # URLs
    pdf_url: Optional[str] = Field(default=None)
    xml_url: Optional[str] = Field(default=None)

    # Helpful metadata if present in CSV
    org_name: Optional[str] = Field(default=None, index=True)
    dln: Optional[str] = Field(default=None)         # if provided
    object_id: Optional[str] = Field(default=None)   # if provided

    # Provenance
    index_url: Optional[str] = Field(default=None)
    ingested_at: datetime = Field(default_factory=datetime.utcnow)

    # Raw capture for troubleshooting
    raw_csv_row: Optional[str] = Field(default=None)


class BmfOrg(SQLModel, table=True):
    """
    Minimal projection of your EO-BMF table to join on EIN and geography.

    If your real BMF table name/columns differ, adjust the __tablename__/fields.
    """
    __tablename__ = "eo_bmf"

    id: Optional[int] = Field(default=None, primary_key=True)
    ein: Optional[str] = Field(default=None, index=True)
    city: Optional[str] = Field(default=None, index=True)
    state: Optional[str] = Field(default=None, index=True)
    zip: Optional[str] = Field(default=None, index=True)


# ---- SQLite auto-migration ---------------------------------------------------

_REQUIRED_COLS: Dict[str, str] = {
    "ein": "TEXT",
    "src_year": "INTEGER",
    "form_type": "TEXT",
    "tax_period_end": "TEXT",
    "pdf_url": "TEXT",
    "xml_url": "TEXT",
    "org_name": "TEXT",
    "dln": "TEXT",
    "object_id": "TEXT",
    "index_url": "TEXT",
    "ingested_at": "TEXT",
    "raw_csv_row": "TEXT",
}

def _ensure_sqlite_columns(engine: Engine, table: str = "irs_990_index") -> None:
    if engine.dialect.name != "sqlite":
        return
    with engine.connect() as conn:
        cols = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        existing = {row[1] for row in cols}
        missing = [c for c in _REQUIRED_COLS if c not in existing]
        for col in missing:
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {_REQUIRED_COLS[col]}"))
        conn.commit()


# ---- Fetch helpers -----------------------------------------------------------

TEGE_LISTING = "https://www.irs.gov/downloads/irs-tege"

import time
from urllib.parse import urljoin, urlparse

_DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) "
        "Gecko/20100101 Firefox/140.0"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.5",
}

def _fetch_text(url_or_path: str, timeout: float = 180.0) -> str:
    if url_or_path.startswith(("http://", "https://")):
        with httpx.Client(timeout=timeout, headers=_DEFAULT_HEADERS, follow_redirects=True) as cx:
            r = cx.get(url_or_path)
            r.raise_for_status()
            return r.text
    return Path(url_or_path).read_text(encoding="utf-8")

def _fetch_bytes(url_or_path: str, timeout: float = 180.0) -> bytes:
    if url_or_path.startswith(("http://", "https://")):
        with httpx.Client(timeout=timeout, headers=_DEFAULT_HEADERS, follow_redirects=True) as cx:
            r = cx.get(url_or_path)
            r.raise_for_status()
            return r.content
    return Path(url_or_path).read_bytes()


# Example filenames we’ve seen:
#   index-20250115-raas.CSV  (description: “2024 Form 990 PDF Index”)
# We’ll pick the newest by the YYYYMMDD portion.
_RASS_PATTERN = re.compile(r'href="(?P<url>https://www\.irs\.gov/pub/irs-tege/index-(?P<stamp>\d{8})-raas\.CSV)"', re.I)

import re
from urllib.parse import urljoin

TEGE_LISTING = "https://www.irs.gov/downloads/irs-tege"

# Accept relative OR absolute hrefs, CSV/CSV casing
_RAAS_HREF = re.compile(
    r'href="(?P<href>(?:https?://[^"]+)?/pub/irs-tege/index-(?P<stamp>\d{8})-raas\.(?:csv|CSV))"',
    re.I,
)

# Plain-text fallback if the listing doesn't render <a> with href
_RAAS_TEXT = re.compile(
    r'index-(?P<stamp>\d{8})-raas\.(?:csv|CSV)',
    re.I,
)

# ---- Discovery: pick newest item whose description contains "Form 990 PDF Index"
# The listing renders rows with an anchor (href) and a description string.
# We'll scan first few pages and collect (stamp, href, desc) and pick the newest 'Form 990 PDF Index'.
_HREF_RE = re.compile(r'href="(?P<href>/pub/irs-tege/index-(?P<stamp>\d{8})-raas\.(?:CSV|csv))"', re.I)
_DESC_RE = re.compile(r'>(?P<name>index-(?P<stamp>\d{8})-raas\.(?:CSV|csv))\s*</a>.*?Description\s*(?::|</[^>]+>)*\s*(?P<desc>[^<\n]+)', re.I | re.S)

def _discover_index_csv_by_description(debug: bool = False) -> str | None:
    pages = []
    try:
        pages.append(_fetch_text(TEGE_LISTING))
    except Exception:
        pass
    for p in (1, 2, 3, 4):
        try:
            pages.append(_fetch_text(f"{TEGE_LISTING}?page={p}"))
        except Exception:
            pass

    candidates: list[tuple[str, str, str]] = []  # (stamp, abs_url, desc)
    for html in pages:
        # fast path: paired name/desc on same row
        for m in _DESC_RE.finditer(html):
            desc = (m.group("desc") or "").strip()
            if "form 990 pdf index" in desc.lower():
                stamp = m.group("stamp")
                name = m.group("name")
                href = f"/pub/irs-tege/{name}"
                abs_url = urljoin("https://www.irs.gov", href)
                candidates.append((stamp, abs_url, desc))

        # fallback: if description parsing misses, at least collect hrefs
        for m in _HREF_RE.finditer(html):
            stamp = m.group("stamp")
            href = m.group("href")
            abs_url = urljoin("https://www.irs.gov", href)
            # we don't know desc here; mark generic
            candidates.append((stamp, abs_url, ""))

    # Prefer those explicitly labeled "Form 990 PDF Index"
    labeled = [(s, u, d) for (s, u, d) in candidates if "form 990 pdf index" in d.lower()]
    pool = labeled if labeled else candidates
    if not pool:
        return None

    pool.sort(key=lambda t: t[0])  # newest stamp last
    chosen = pool[-1][1]
    if debug:
        print(f"[discovery] chosen RAAS: {chosen}")
    return chosen



# ---- Parsing -----------------------------------------------------------------

# The RAAS CSV column set is not formally fixed across years in IRS docs.
# Common fields we see: EIN, FormType, TaxPeriod (or TaxPeriodEndDt),
# PDF URL, XML URL (often absent in PDF-focused indexes), maybe DLN/ObjectId.
# We map flexibly by header name.
_FIELD_MAP = {
    "ein": {"ein", "EIN"},
    "form_type": {"formtype", "FormType"},
    "tax_period_end": {"taxperiod", "taxperiodend", "TaxPeriodEndDt", "TaxPeriod"},
    "pdf_url": {"pdf", "pdfurl", "PDFURL", "PdfUrl"},
    "xml_url": {"xml", "xmlurl", "XMLURL", "XmlUrl"},
    "org_name": {"name", "organizationname", "OrgName", "OrganizationName"},
    "dln": {"dln", "DLN"},
    "object_id": {"objectid", "ObjectId"},
}

def _normalize_header(name: str) -> str:
    return re.sub(r'[^a-z0-9]+', '', name.strip().lower())

def _row_to_record(row: Dict[str, str]) -> Dict[str, Optional[str]]:
    norm = { _normalize_header(k): v for k, v in row.items() }
    rec: Dict[str, Optional[str]] = {}
    for out, keys in _FIELD_MAP.items():
        for k in keys:
            nk = _normalize_header(k)
            if nk in norm and norm[nk]:
                rec[out] = norm[nk].strip()
                break
        else:
            rec[out] = None
    # standardize EIN to 9 chars if possible
    if rec.get("ein"):
        rec["ein"] = rec["ein"].zfill(9) if rec["ein"].isdigit() and len(rec["ein"]) <= 9 else rec["ein"]
    return rec


# ---- Filtering via BMF -------------------------------------------------------

def _ci(s: Optional[str]) -> Optional[str]:
    return s.upper().strip() if s else s

def _norm_zip5(z: Optional[str]) -> Optional[str]:
    if not z:
        return None
    z = z.strip()
    return z[:5] if len(z) >= 5 and z[:5].isdigit() else z

def _matched_local(session: Session,
                   ein: Optional[str],
                   allow_zips: set[str],
                   allow_zip_prefixes: set[str],
                   allow_cities: set[str],
                   allow_states: set[str]) -> bool:
    """
    Check BMF for this EIN and apply geography filters.
    Empty allowlists are treated as non-restrictive.
    """
    if not ein:
        return False
    org = session.exec(select(BmfOrg).where(BmfOrg.ein == ein)).first()
    if not org:
        return False

    z = _norm_zip5(org.zip)
    c = _ci(org.city)
    s = _ci(org.state)

    if allow_zips and (z not in allow_zips):
        return False
    if allow_zip_prefixes and (not (z and any(z.startswith(p) for p in allow_zip_prefixes))):
        return False
    if allow_cities and (c not in allow_cities):
        return False
    if allow_states and (s not in allow_states):
        return False
    return True


# ---- Public API --------------------------------------------------------------

@dataclass
class LoadStats:
    src_year: int
    index_url: str
    seen: int = 0
    matched_geo: int = 0
    inserted: int = 0
    updated: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "src_year": self.src_year,
            "index_url": self.index_url,
            "seen": self.seen,
            "matched_geo": self.matched_geo,
            "inserted": self.inserted,
            "updated": self.updated,
        }


def load_990_index(
    src_year: int,
    index_url: Optional[str] = None,
    dry_run: bool = False,
    zip_allow: Iterable[str] | None = None,
    zip_prefix_allow: Iterable[str] | None = None,
    city_allow: Iterable[str] | None = None,
    state_allow: Iterable[str] | None = None,
) -> Dict[str, Any]:
    """
    Load the Form 990 RAAS CSV index for a year, filter by BMF geography, upsert.
    """
    engine = make_engine()
    SQLModel.metadata.create_all(engine)
    _ensure_sqlite_columns(engine)

    # Normalize filters
    zset = {p.strip() for p in (zip_allow or []) if p.strip()}
    zpset = {p.strip() for p in (zip_prefix_allow or []) if p.strip()}
    cset = {_ci(p) for p in (city_allow or []) if p.strip()}
    sset = {_ci(p) for p in (state_allow or []) if p.strip()}

    # Discover index URL if not provided
    url = index_url or _discover_index_csv_by_description(debug=True)
    if not url:
        raise SystemExit("Could not discover index CSV from IRS listing. Use --index-url.")

    # Fetch CSV bytes and parse
    csv_bytes = _fetch_bytes(url, referer="https://www.irs.gov/downloads/irs-tege")
    text = csv_bytes.decode("utf-8", errors="replace")
    rdr = csv.DictReader(io.StringIO(text))
    stats = LoadStats(src_year=src_year, index_url=url)

    with session_scope(engine) as sx:
        for row in rdr:
            stats.seen += 1
            rec = _row_to_record(row)
            if not _matched_local(sx, rec.get("ein"), zset, zpset, cset, sset):
                continue
            stats.matched_geo += 1

            # Key: (ein, tax_period_end, form_type, src_year)
            stmt = select(Irs990Index).where(
                Irs990Index.ein == (rec.get("ein") or ""),
                Irs990Index.tax_period_end == (rec.get("tax_period_end") or ""),
                Irs990Index.form_type == (rec.get("form_type") or ""),
                Irs990Index.src_year == src_year,
            )
            existing = sx.exec(stmt).first()

            model = Irs990Index(
                ein=rec.get("ein") or "",
                src_year=src_year,
                form_type=rec.get("form_type"),
                tax_period_end=rec.get("tax_period_end"),
                pdf_url=rec.get("pdf_url"),
                xml_url=rec.get("xml_url"),
                org_name=rec.get("org_name"),
                dln=rec.get("dln"),
                object_id=rec.get("object_id"),
                index_url=url,
                raw_csv_row=",".join([row.get(k, "") for k in rdr.fieldnames or []]),
            )

            if dry_run:
                continue

            if existing:
                for fld in ["pdf_url", "xml_url", "org_name", "dln", "object_id", "index_url", "raw_csv_row"]:
                    setattr(existing, fld, getattr(model, fld))
                stats.updated += 1
            else:
                sx.add(model)
                stats.inserted += 1

    return stats.as_dict()


def main(argv: Optional[List[str]] = None) -> int:
    import argparse, json
    ap = argparse.ArgumentParser(
        prog="load-990-index",
        description="Load IRS Form 990 PDF index (RAAS CSV) for a year; filter via BMF geography.",
    )
    ap.add_argument("--year", type=int, required=True, help="Tax year of the index (e.g., 2024).")
    ap.add_argument("--index-url", default="", help="Override auto-discovery with a direct CSV URL.")
    ap.add_argument("--dry-run", action="store_true", help="Parse and filter only; no DB writes.")
    ap.add_argument("--zip-allow", default="", help="Comma-separated ZIPs to include (5-digit).")
    ap.add_argument("--zip-prefix-allow", default="", help="Comma-separated ZIP prefixes (e.g., 648).")
    ap.add_argument("--city-allow", default="", help="Comma-separated cities (case-insensitive).")
    ap.add_argument("--state-allow", default="", help="Comma-separated states (e.g., MO,KS).")
    ap.add_argument("--debug", action="store_true")

    args = ap.parse_args(argv)

    def split(s: str) -> List[str]:
        return [p.strip() for p in s.split(",") if p.strip()]

    # pass through:
    res = load_990_index(
        src_year=args.year,
        index_url=(args.index_url or None),
        dry_run=args.dry_run,
        zip_allow=split(args.zip_allow),
        zip_prefix_allow=split(args.zip_prefix_allow),
        city_allow=split(args.city_allow),
        state_allow=split(args.state_allow),
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
