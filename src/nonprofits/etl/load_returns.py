from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Iterable

from sqlmodel import select

from nonprofits.db import make_engine, session_scope
from nonprofits.models import Irs990Return
from nonprofits.config import get_settings
from nonprofits.etl.parse_990_header import ParsedHeader


def region_allows(header: ParsedHeader) -> bool:
    s = get_settings()
    # Prefer zip allowlist if present on record
    if header.zip_code:
        z5 = header.zip_code.strip()[:5]
        if s.zip_allowlist and z5 in s.zip_allowlist:
            return True
    # Fall back to city/state match
    if header.city and header.state:
        if header.city.strip().upper() in (c.upper() for c in s.city_allowlist) and \
           header.state.strip().upper() in (st.upper() for st in s.state_allowlist):
            return True
    return False


def upsert_headers(headers: Iterable[ParsedHeader], source_bundle: str, content_sha256: str | None, xml_url: str | None = None) -> int:
    """
    Upsert ParsedHeader records into irs_990_return; returns count inserted/updated.
    """
    engine = make_engine()
    changed = 0
    now = datetime.utcnow()

    with session_scope(engine) as sx:
        for h in headers:
            if not region_allows(h):
                continue

            stmt = select(Irs990Return).where(
                (Irs990Return.ein == h.ein) &
                (Irs990Return.tax_period == h.tax_period) &
                (Irs990Return.return_type == h.return_type)
            )
            row = sx.exec(stmt).first()
            if row:
                # update selected fields
                row.org_legal_name = row.org_legal_name or h.org_legal_name
                row.mailing_address_line1 = row.mailing_address_line1 or h.address_line1
                row.mailing_city = row.mailing_city or h.city
                row.mailing_state = row.mailing_state or h.state
                row.mailing_zip = row.mailing_zip or h.zip_code
                row.zip5 = row.zip5 or (h.zip_code[:5] if h.zip_code else None)
                row.source_bundle = row.source_bundle or source_bundle
                row.content_sha256 = row.content_sha256 or content_sha256
                row.xml_url = row.xml_url or xml_url
                row.parsed_at = now
                sx.add(row)
                changed += 1
            else:
                sx.add(Irs990Return(
                    ein=h.ein,
                    tax_period=h.tax_period,
                    return_type=h.return_type,
                    org_legal_name=h.org_legal_name,
                    mailing_address_line1=h.address_line1,
                    mailing_city=h.city,
                    mailing_state=h.state,
                    mailing_zip=h.zip_code,
                    zip5=(h.zip_code[:5] if h.zip_code else None),
                    source_bundle=source_bundle,
                    content_sha256=content_sha256,
                    xml_url=xml_url,
                    parsed_at=now,
                ))
                changed += 1
    return changed
