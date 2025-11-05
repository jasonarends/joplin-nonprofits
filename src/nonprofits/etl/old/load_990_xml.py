from __future__ import annotations
"""
TEOS XML loader for IRS Form 990 series (discovery + ingest + archive)
with verbose logs and robust ZIP handling:
  - zipfile (fast, default)
  - libarchive fallback (many methods)
  - 7-Zip CLI fallback (Deflate64, huge/batch archives)

Discovery probes YYYY_TEOS_XML_{MM}{S}.zip until 404.
Filters by ZIP/city/state and/or EIN (from BMF).
Parses light header from each XML.
Optionally saves raw XML to disk.
Upserts compact index rows (irs_990_return).
"""

import io
import os
import sys
import time
import json
import hashlib
import zipfile
import shutil
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Iterable, Dict, Any, List, Set, Tuple, Iterator

import httpx
from sqlmodel import Field, SQLModel, select
from sqlalchemy import text
from sqlalchemy.engine import Engine
import xml.etree.ElementTree as ET

from nonprofits.db import make_engine, session_scope


# ----------------------------- logging helpers ------------------------------

VERBOSE = 0  # 0=silent, 1=info, 2=debug


def vlog(level: int, msg: str) -> None:
    if VERBOSE >= level:
        print(msg)


# ----------------------------- DB models -------------------------------------

class Irs990Return(SQLModel, table=True):
    __tablename__ = "irs_990_return"

    id: Optional[int] = Field(default=None, primary_key=True)

    # identity
    ein: Optional[str] = Field(default=None, index=True)
    tax_period_end: Optional[str] = Field(default=None, index=True)  # YYYY-MM-DD
    tax_period: Optional[str] = Field(default=None, index=True)  # e.g., "2024-12"
    return_type: Optional[str] = Field(default=None, index=True)

    form_type: Optional[str] = Field(default=None, index=True)

    # org
    org_name: Optional[str] = Field(default=None, index=True)
    city: Optional[str] = Field(default=None, index=True)
    state: Optional[str] = Field(default=None, index=True)
    zip: Optional[str] = Field(default=None, index=True)

    # extras
    return_timestamp: Optional[str] = Field(default=None, index=True)
    submission_id: Optional[str] = Field(default=None, index=True)
    object_id: Optional[str] = Field(default=None, index=True)

    # provenance
    year: Optional[int] = Field(default=None, index=True)
    zip_url: Optional[str] = Field(default=None)
    zip_member: Optional[str] = Field(default=None)

    # raw
    xml_sha256: Optional[str] = Field(default=None, index=True)
    xml_head4k: Optional[str] = Field(default=None)
    xml_path: Optional[str] = Field(default=None)
    ingested_at: datetime = Field(default_factory=datetime.utcnow)


class BmfOrg(SQLModel, table=True):
    __tablename__ = "organization_bmf"
    id: Optional[int] = Field(default=None, primary_key=True)
    ein: Optional[str] = Field(default=None, index=True)
    city: Optional[str] = Field(default=None, index=True)
    state: Optional[str] = Field(default=None, index=True)
    zip: Optional[str] = Field(default=None, index=True)


_REQUIRED_COLS: Dict[str, str] = {
    "ein": "TEXT", "tax_period": "TEXT", "tax_period_end": "TEXT", "form_type": "TEXT", "return_type": "TEXT",
    "org_name": "TEXT", "city": "TEXT", "state": "TEXT", "zip": "TEXT",
    "return_timestamp": "TEXT", "submission_id": "TEXT", "object_id": "TEXT",
    "year": "INTEGER", "zip_url": "TEXT", "zip_member": "TEXT",
    "xml_sha256": "TEXT", "xml_head4k": "TEXT", "xml_path": "TEXT", "ingested_at": "TEXT",
}

def _ensure_sqlite_columns(engine: Engine, table: str = "irs_990_return") -> None:
    if engine.dialect.name != "sqlite":
        return
    with engine.connect() as conn:
        cols = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
        existing = {row[1] for row in cols}
        for col, typ in _REQUIRED_COLS.items():
            if col not in existing:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {col} {typ}"))
        conn.commit()

from datetime import datetime

def _derive_tax_period(tax_period_end: Optional[str]) -> Optional[str]:
    """
    Convert TaxPeriodEnd date -> 'YYYY-MM' tax period key.
    Accepts 'YYYY-MM-DD' or 'YYYYMMDD'; returns None if unknown.
    """
    if not tax_period_end:
        return None
    s = tax_period_end.strip()
    for fmt in ("%Y-%m-%d", "%Y%m%d"):
        try:
            dt = datetime.strptime(s, fmt)
            return f"{dt.year:04d}-{dt.month:02d}"
        except ValueError:
            pass
    # try 'YYYY-MM' passthrough
    if len(s) == 7 and s[4] == "-":
        return s
    # try 'YYYYMM'
    if len(s) == 6 and s.isdigit():
        return f"{s[:4]}-{s[4:]}"
    return None

# ---------------------------- HTTP helpers -----------------------------------

def _http_get(url: str, timeout: float = 240.0, retries: int = 3, backoff: float = 1.0) -> httpx.Response:
    last_exc: Optional[Exception] = None
    for attempt in range(retries):
        try:
            with httpx.Client(timeout=timeout) as cx:
                r = cx.get(url, follow_redirects=True)
                r.raise_for_status()
                return r
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                raise
            last_exc = e
            vlog(2, f"http {e.response.status_code} on {url}; retrying ({attempt+1}/{retries})")
        except Exception as e:
            last_exc = e
            vlog(2, f"http error on {url}: {e}; retrying ({attempt+1}/{retries})")
        time.sleep(backoff * (2 ** attempt))
    assert last_exc is not None
    raise last_exc


def _fetch_bytes_allow_404(url: str, timeout: float = 240.0) -> Optional[bytes]:
    try:
        return _http_get(url, timeout=timeout).content
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 404:
            return None
        raise


# ---------------------------- Discovery --------------------------------------

def _discover_year_zip_urls(
    year: int,
    max_months: int = 12,
    suffixes: tuple[str, ...] = ("A", "B", "C"),
) -> List[str]:
    base = f"https://apps.irs.gov/pub/epostcard/990/xml/{year}"
    urls: List[str] = []
    vlog(1, f"[discover] year={year} months=1..{max_months} suffixes={''.join(suffixes)}")
    for m in range(1, max_months + 1):
        mm = f"{m:02d}"
        month_hits = 0
        for s in suffixes:
            url = f"{base}/{year}_TEOS_XML_{mm}{s}.zip"
            try:
                _http_get(url, timeout=20.0, retries=1)
                urls.append(url)
                month_hits += 1
                vlog(2, f"[discover] OK {url}")
            except httpx.HTTPStatusError as he:
                if he.response.status_code == 404:
                    vlog(2, f"[discover] 404 {url} (stop month suffix scan)")
                    break
                vlog(2, f"[discover] HTTP {he.response.status_code} {url} (continue)")
            except Exception as e:
                vlog(2, f"[discover] error {url}: {e} (continue)")
        vlog(1, f"[discover] month {mm}: {month_hits} file(s)")
    vlog(1, f"[discover] total found: {len(urls)}")
    return urls


# ---------------------------- XML parsing ------------------------------------

def _t(elem: Optional[ET.Element]) -> Optional[str]:
    return elem.text.strip() if elem is not None and elem.text else None

def _find_any(root: ET.Element, candidates: List[str]) -> Optional[ET.Element]:
    for tag in candidates:
        res = root.find(f".//{{*}}{tag}")
        if res is not None and _t(res):
            return res
    for tag in candidates:
        res = root.find(f".//{{*}}{tag}")
        if res is not None:
            return res
    return None

def _norm_zip5(z: Optional[str]) -> Optional[str]:
    if not z:
        return None
    z = z.strip()
    return z[:5] if len(z) >= 5 and z[:5].isdigit() else z

def _parse_return(xml_bytes: bytes) -> Dict[str, Optional[str]]:
    """
    Namespace-agnostic header parse; works across 990/990EZ/990PF variants.
    """
    root = ET.fromstring(xml_bytes)

    ein = _t(_find_any(root, ["EIN", "EmployerIdentificationNumber"]))
    if ein:
        ein = ein.zfill(9) if ein.isdigit() and len(ein) <= 9 else ein

    org = _t(_find_any(root, ["BusinessNameLine1Txt", "BusinessNameLine1", "BusinessName", "NameOfOrganization"]))
    city = _t(_find_any(root, ["CityNm", "City", "USCity"]))
    state = _t(_find_any(root, ["StateAbbreviationCd", "State", "USState"]))
    zipc = _norm_zip5(_t(_find_any(root, ["ZIPCd", "ZIPCode", "USZIP"])))

    tax_period_end = _t(_find_any(root, ["TaxPeriodEndDt", "TaxPeriodEndDate"]))
    form_type = _t(_find_any(root, ["ReturnTypeCd", "ReturnType"]))

    rts = _t(_find_any(root, ["ReturnTs", "ReturnTimestamp"]))
    subm = _t(_find_any(root, ["SubmissionId", "SubmissionID"]))
    objid = _t(_find_any(root, ["ObjectId", "ObjectID"]))

    return {
        "ein": ein, "org_name": org, "city": city, "state": state, "zip": zipc,
        "tax_period_end": tax_period_end, "form_type": form_type,
        "return_timestamp": rts, "submission_id": subm, "object_id": objid,
    }


# ---------------------------- Filtering --------------------------------------

def _ci(s: Optional[str]) -> Optional[str]:
    return s.upper().strip() if s else s

def _match_geo(
    rec: Dict[str, Optional[str]],
    zset: Set[str], zpset: Set[str], cset: Set[str], sset: Set[str],
) -> bool:
    if not (zset or zpset or cset or sset):
        return True
    z = rec.get("zip")
    c = _ci(rec.get("city"))
    s = _ci(rec.get("state"))
    if zset and (z not in zset):
        return False
    if zpset and (not (z and any(z.startswith(p) for p in zpset))):
        return False
    if cset and (c not in cset):
        return False
    if sset and (s not in sset):
        return False
    return True

def _match_ein(rec: Dict[str, Optional[str]], ein_allow: Set[str]) -> bool:
    if not ein_allow:
        return True
    e = rec.get("ein")
    return bool(e and e in ein_allow)


# ---------------------------- ZIP reading backends ---------------------------

def _iter_xml_members_zipfile(zbytes: bytes) -> Iterator[Tuple[str, bytes]]:
    """Yield (name, bytes) for *.xml members using Python's zipfile."""
    with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
        for m in zf.infolist():
            if m.is_dir() or not m.filename.lower().endswith(".xml"):
                continue
            yield m.filename, zf.read(m)

def _iter_xml_members_libarchive(zbytes: bytes) -> Iterator[Tuple[str, bytes]]:
    import libarchive.public as libarc  # may raise if not installed
    with libarc.memory_reader(zbytes) as entries:
        for entry in entries:
            name = entry.pathname
            if not name or not name.lower().endswith(".xml"):
                for _ in entry.get_blocks():
                    pass
                continue
            chunks = []
            for blk in entry.get_blocks():
                chunks.append(blk)
            yield name, b"".join(chunks)

import tempfile
import glob

def _sevenzip_cmd(prefer_7zz: bool = True) -> Optional[str]:
    cmd = shutil.which("7zz") if prefer_7zz else None
    if cmd:
        return cmd
    return shutil.which("7z")

def _extract_with_7zip_to_dir(zip_path: str, out_dir: Path) -> None:
    """
    Bulk-extract the archive into out_dir using 7z.
    """
    cmd = _sevenzip_cmd()
    if not cmd:
        raise RuntimeError("7-Zip CLI not found. Install '7zip' (7zz) or 'p7zip-full' (7z).")

    # -bsp1 prints progress to stdout; we surface it only at VERBOSE>=2
    args = [cmd, "x", "-y", f"-o{str(out_dir)}", zip_path]
    vlog(1, f"[7zip] extracting -> {out_dir}")
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    assert proc.stdout is not None
    lines = 0
    for line in proc.stdout:
        lines += 1
        if VERBOSE >= 2 and (lines % 50 == 0 or "ing  " in line or "Everything is Ok" in line):
            print(f"[7zip] {line.strip()}")
    ret = proc.wait()
    if ret != 0:
        raise RuntimeError(f"7z extract returned {ret}")

def _iter_xml_members_7zip_bulk(zip_path: str, limit: int = 0) -> Iterator[Tuple[str, bytes]]:
    """
    Extract all entries once, then iterate *.xml on disk (much faster than per-file -so).
    """
    # temp dir for this archive
    root = Path(tempfile.mkdtemp(prefix="irs990_extract_"))
    try:
        _extract_with_7zip_to_dir(zip_path, root)
        # walk *.xml
        count = 0
        # glob recursively; IRS zips are flat, but glob handles future changes
        for p in root.rglob("*.xml"):
            try:
                yield p.name, p.read_bytes()
            except Exception as e:
                vlog(2, f"[7zip] read error {p}: {e}")
                continue
            count += 1
            if VERBOSE >= 2 and (count % 2000 == 0):
                print(f"[7zip] iterated {count} xml...")
            if limit > 0 and count >= limit:
                break
    finally:
        # cleanup handled by caller if keep_temp; otherwise remove here
        pass  # we let caller delete the parent temp dir

def _iter_xml_members(
    zbytes: bytes,
    tmpdir: Optional[Path] = None,
    keep_temp: bool = False,
    limit: int = 0,
) -> Tuple[str, Iterator[Tuple[str, bytes]]]:
    """
    Decide backend with a PROBE READ. If Deflate64/unsupported: write archive to tmp,
    bulk-extract with 7z into a temp dir, iterate files, and (optionally) clean up.
    """
    # 1) Try zipfile with a real read probe
    try:
        bio = io.BytesIO(zbytes)
        with zipfile.ZipFile(bio) as zf:
            first_xml = next((m for m in zf.infolist()
                              if (not m.is_dir()) and m.filename.lower().endswith(".xml")), None)
            if first_xml is not None:
                _ = zf.read(first_xml)  # probe read
            return "zipfile", _iter_xml_members_zipfile(zbytes)
    except (NotImplementedError, zipfile.BadZipFile):
        pass

    # 2) Try libarchive
    try:
        import libarchive.public as _  # noqa: F401
        return "libarchive", _iter_xml_members_libarchive(zbytes)
    except Exception:
        pass

    # 3) 7-Zip bulk extract: temp archive + temp out dir
    cmd = _sevenzip_cmd()
    if not cmd:
        raise RuntimeError("This ZIP needs Deflate64 support. Install '7zip' (7zz) or 'p7zip-full' (7z).")

    base_tmp = tmpdir if tmpdir else Path(os.getenv("TMPDIR") or "/tmp")
    work = base_tmp / f"irs990_zip_{int(time.time()*1000)}"
    work.mkdir(parents=True, exist_ok=True)
    zpath = work / "archive.zip"
    zpath.write_bytes(zbytes)
    vlog(1, f"[7zip] temp archive at {zpath}")

    # child directory for extraction
    outdir = work / "out"
    outdir.mkdir(parents=True, exist_ok=True)

    def iterator() -> Iterator[Tuple[str, bytes]]:
        # extract then iterate; cleanup at end if not keeping
        _extract_with_7zip_to_dir(str(zpath), outdir)
        count = 0
        for p in outdir.rglob("*.xml"):
            try:
                yield p.name, p.read_bytes()
            except Exception as e:
                vlog(2, f"[7zip] read error {p}: {e}")
                continue
            count += 1
            if VERBOSE >= 2 and (count % 2000 == 0):
                print(f"[7zip] iterated {count} xml...")
            if limit > 0 and count >= limit:
                break
        if not keep_temp:
            try:
                shutil.rmtree(work, ignore_errors=True)
            except Exception:
                pass

    return "sevenzip", iterator()


# ---------------------------- Loader -----------------------------------------

@dataclass
class Stats:
    year: int
    discovered: int
    seen_files: int = 0
    parsed: int = 0
    matched_geo: int = 0
    matched_ein: int = 0
    inserted: int = 0
    updated: int = 0
    saved_xml: int = 0
    zip_404s: int = 0
    zip_errors: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return {
            "year": self.year,
            "discovered_zip_urls": self.discovered,
            "seen_files": self.seen_files,
            "parsed": self.parsed,
            "matched_geo": self.matched_geo,
            "matched_ein": self.matched_ein,
            "inserted": self.inserted,
            "updated": self.updated,
            "saved_xml": self.saved_xml,
            "zip_404s": self.zip_404s,
            "zip_errors": self.zip_errors,
        }


def load_990_xml(
    year: int,
    zips: Optional[List[str]] = None,
    discover: bool = False,
    save_xml_dir: Optional[str] = None,
    zip_allow: Iterable[str] | None = None,
    zip_prefix_allow: Iterable[str] | None = None,
    city_allow: Iterable[str] | None = None,
    state_allow: Iterable[str] | None = None,
    ein_allow_from_bmf: bool = False,
    dry_run: bool = False,
    max_months: int = 12,
    suffixes: str = "ABC",
    tmp_dir: Optional[str] = None,
    keep_temp: bool = False,
    limit_per_zip: int = 0,
) -> Dict[str, Any]:
    engine = make_engine()
    SQLModel.metadata.create_all(engine)
    _ensure_sqlite_columns(engine)

    # Normalize filters
    zset = {z.strip() for z in (zip_allow or []) if z.strip()}
    zpset = {p.strip() for p in (zip_prefix_allow or []) if p.strip()}
    cset = {_ci(c) for c in (city_allow or []) if c.strip()}
    sset = {_ci(s) for s in (state_allow or []) if s.strip()}

    # EIN whitelist from BMF
    ein_allow: Set[str] = set()
    if ein_allow_from_bmf:
        with session_scope(engine) as sx:
            rows = sx.exec(select(BmfOrg.ein)).all()
            for (e,) in rows:
                if e:
                    ein_allow.add(e.strip())

    # Discover zips
    urls: List[str] = []
    if discover:
        urls = _discover_year_zip_urls(year, max_months=max_months, suffixes=tuple(suffixes))
    if zips:
        for u in zips:
            if u not in urls:
                urls.append(u)

    stats = Stats(year=year, discovered=len(urls))
    vlog(1, f"[run] year={year} discovered_urls={len(urls)} dry_run={dry_run}")
    if not urls:
        return stats.as_dict()

    for i, zip_url in enumerate(urls, 1):
        vlog(1, f"[zip {i}/{len(urls)}] GET {zip_url}")
        zbytes = _fetch_bytes_allow_404(zip_url)
        if zbytes is None:
            vlog(1, f"[zip {i}/{len(urls)}] 404 (skip)")
            stats.zip_404s += 1
            continue

        try:
            backend, it = _iter_xml_members(zbytes, tmpdir=Path(tmp_dir) if tmp_dir else None,
                                keep_temp=keep_temp, limit=limit_per_zip)

            member_count = 0
            with session_scope(engine) as sx:
                for name, xml_bytes in it:
                    member_count += 1
                    _process_xml_member(
                        sx=sx,
                        xml_bytes=xml_bytes,
                        member_name=name,
                        year=year,
                        zip_url=zip_url,
                        save_xml_dir=save_xml_dir,
                        dry_run=dry_run,
                        zset=zset, zpset=zpset, cset=cset, sset=sset,
                        ein_allow=ein_allow,
                        stats=stats,
                    )
            vlog(1, f"[zip {i}/{len(urls)}] OK backend={backend} xml_files={member_count}")
        except RuntimeError as e:
            stats.zip_errors += 1
            vlog(1, f"[zip {i}/{len(urls)}] error: {e} (install 7zip/7zz or libarchive)")
        except Exception as e:
            stats.zip_errors += 1
            vlog(1, f"[zip {i}/{len(urls)}] error: {e} (skip)")

    return stats.as_dict()


def _process_xml_member(
    sx,
    xml_bytes: bytes,
    member_name: str,
    year: int,
    zip_url: str,
    save_xml_dir: Optional[str],
    dry_run: bool,
    zset: Set[str], zpset: Set[str], cset: Set[str], sset: Set[str],
    ein_allow: Set[str],
    stats: Stats,
) -> None:
    stats.seen_files += 1

    try:
        rec = _parse_return(xml_bytes)
    except Exception:
        vlog(2, f"[xml] parse error member={member_name}")
        return

    stats.parsed += 1

    if not _match_geo(rec, zset, zpset, cset, sset):
        return
    stats.matched_geo += 1

    if ein_allow and not _match_ein(rec, ein_allow):
        return
    if ein_allow:
        stats.matched_ein += 1

    # compute period key
    tax_period_end = rec.get("tax_period_end")
    tax_period_key = _derive_tax_period(tax_period_end)

    # map form/return type (defensive)
    form_type = rec.get("form_type")
    return_type = form_type  # align with DB naming

    # sanity: don't try to insert if we cannot satisfy NOT NULL
    if tax_period_key is None:
        vlog(2, f"[xml] skipping: cannot derive tax_period from {tax_period_end} member={member_name}")
        return

    sha = hashlib.sha256(xml_bytes).hexdigest()
    head4k = xml_bytes[:4096].decode("utf-8", errors="replace")

    xml_path_str: Optional[str] = None
    if save_xml_dir and not dry_run:
        base = Path(save_xml_dir)
        base.mkdir(parents=True, exist_ok=True)
        ein_dir = base / str(year) / (rec.get("ein") or "unknown")
        ein_dir.mkdir(parents=True, exist_ok=True)
        fname = Path(member_name).name
        if not fname.lower().endswith(".xml"):
            fname = f"{fname}.xml"
        target = ein_dir / fname
        if not target.exists() or hashlib.sha256(target.read_bytes()).hexdigest() != sha:
            target.write_bytes(xml_bytes)
        xml_path_str = str(target)
        stats.saved_xml += 1

    # --- upsert using DB uniqueness (ein, tax_period, return_type)
    stmt = select(Irs990Return).where(
        Irs990Return.ein == (rec.get("ein") or ""),
        Irs990Return.tax_period == tax_period_key,
        Irs990Return.return_type == (return_type or ""),
    )
    existing = sx.exec(stmt).first()

    row = Irs990Return(
        ein=rec.get("ein"),
        tax_period_end=tax_period_end,
        tax_period=tax_period_key,          # <— NEW: satisfies NOT NULL
        form_type=form_type,                # still keep for convenience
        return_type=return_type,            # <— NEW: aligns with DB uniqueness
        org_name=rec.get("org_name"),
        city=rec.get("city"),
        state=rec.get("state"),
        zip=rec.get("zip"),
        return_timestamp=rec.get("return_timestamp"),
        submission_id=rec.get("submission_id"),
        object_id=rec.get("object_id"),
        year=year,
        zip_url=zip_url,
        zip_member=member_name,
        xml_sha256=sha,
        xml_head4k=head4k,
        xml_path=xml_path_str,
    )

    if dry_run:
        return

    if existing:
        for fld in [
            "org_name","city","state","zip","return_timestamp",
            "submission_id","object_id","zip_url","zip_member",
            "xml_sha256","xml_head4k","xml_path","year",
            "tax_period_end","tax_period","form_type","return_type",
        ]:
            setattr(existing, fld, getattr(row, fld))
        stats.updated += 1
    else:
        sx.add(row)
        stats.inserted += 1


# ---------------------------- CLI --------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    import argparse
    global VERBOSE
    ap = argparse.ArgumentParser(
        prog="load-990-xml",
        description="Discover/load TEOS Form 990 XML (monthly zips), filter, archive, and upsert.",
    )
    ap.add_argument("--year", type=int, required=True, help="Year directory (e.g., 2025).")
    ap.add_argument("--discover", action="store_true", help="Probe the IRS server for monthly zips for the given year.")
    ap.add_argument("--zips", default="", help="Comma-separated list of explicit TEOS monthly XML ZIP URLs.")
    ap.add_argument("--dry-run", action="store_true", help="Parse/filter only; no DB writes and no file writes.")
    ap.add_argument("--save-xml-dir", default="", help="If set, write matching raw XMLs under this directory.")

    ap.add_argument("--zip-allow", default="", help="Comma-separated ZIPs (5-digit).")
    ap.add_argument("--zip-prefix-allow", default="", help="Comma ZIP prefixes (e.g., 648).")
    ap.add_argument("--city-allow", default="", help="Comma cities (case-insensitive).")
    ap.add_argument("--state-allow", default="", help="Comma states (e.g., MO,KS).")
    ap.add_argument("--ein-allow-from-bmf", action="store_true",
                   help="If set, restrict to EINs present in organization_bmf.")

    ap.add_argument("--max-months", type=int, default=12, help="Probe up to this many months (default 12).")
    ap.add_argument("--suffixes", default="ABC", help="Suffixes to try per month (e.g., 'AB' or 'ABC').")

    ap.add_argument("-v", "--verbose", action="count", default=0,
                    help="Increase verbosity (-v=info, -vv=debug).")
    ap.add_argument("--vv", action="store_true", help="Alias for -vv.")
    ap.add_argument("--tmp-dir", default="", help="Use this directory for temporary 7z/extract work.")
    ap.add_argument("--keep-temp", action="store_true", help="Do not delete temporary extract dirs (debug).")
    ap.add_argument("--limit-per-zip", type=int, default=0, help="Process at most N XML files per ZIP (0 = no limit).")


    args = ap.parse_args(argv)
    VERBOSE = 2 if args.vv else min(args.verbose, 2)

    def split(s: str) -> List[str]:
        return [p.strip() for p in s.split(",") if p.strip()]

    res = load_990_xml(
        year=args.year,
        discover=args.discover,
        zips=split(args.zips) if args.zips else None,
        save_xml_dir=(args.save_xml_dir or None),
        zip_allow=split(args.zip_allow),
        zip_prefix_allow=split(args.zip_prefix_allow),
        city_allow=split(args.city_allow),
        state_allow=split(args.state_allow),
        ein_allow_from_bmf=args.ein_allow_from_bmf,
        dry_run=args.dry_run,
        max_months=args.max_months,
        suffixes=args.suffixes,
        tmp_dir=(args.tmp_dir or None),
        keep_temp=args.keep_temp,
        limit_per_zip=args.limit_per_zip,
    )

    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
