from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Iterable, Optional, Tuple

from sqlalchemy import delete
from sqlmodel import select

from nonprofits.db import make_engine, session_scope
from nonprofits.models import Irs990Return, Irs990ReturnPerson
from nonprofits.config import get_settings
from .parse_990_header import ParsedHeader
from .parse_990_details import ParsedReturnDetails
from .people import get_or_create_person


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


def apply_return_details(details_batch: Iterable[ParsedReturnDetails]) -> int:
    """
    Update the irs_990_return row with detailed section data, and upsert officer links.
    """
    engine = make_engine()
    updated = 0
    now = datetime.utcnow()

    with session_scope(engine) as sx:
        for details in details_batch:
            hdr = details.header
            def fetch_row(period: str) -> Tuple[Optional[Irs990Return], str]:
                stmt = select(Irs990Return).where(
                    (Irs990Return.ein == hdr.ein) &
                    (Irs990Return.tax_period == period) &
                    (Irs990Return.return_type == hdr.return_type)
                )
                return sx.exec(stmt).first(), period

            row, matched_period = fetch_row(hdr.tax_period)
            if not row and hdr.tax_period and len(hdr.tax_period) == 6 and hdr.tax_period.isdigit():
                alt = f"{hdr.tax_period[:4]}-{hdr.tax_period[4:]}"
                row, matched_period = fetch_row(alt)
            elif not row and hdr.tax_period and len(hdr.tax_period) == 7 and hdr.tax_period[4] == "-":
                alt = hdr.tax_period.replace("-", "")
                row, matched_period = fetch_row(alt)

            if not row:
                continue

            if row.tax_period != matched_period:
                row.tax_period = matched_period

            header = details.header
            if header.org_legal_name:
                row.org_legal_name = header.org_legal_name
            if header.address_line1 and not row.mailing_address_line1:
                row.mailing_address_line1 = header.address_line1
            if header.city:
                row.mailing_city = header.city
            if header.state:
                row.mailing_state = header.state
            if header.zip_code:
                row.mailing_zip = header.zip_code
                if not row.zip5:
                    row.zip5 = header.zip_code[:5]

            def apply_value(field: str, value):
                if value is not None:
                    setattr(row, field, value)

            apply_value("mission_statement", details.mission_statement)
            apply_value("primary_exempt_purpose", details.primary_exempt_purpose)
            apply_value("ntee_code", details.ntee_code)
            apply_value("foundation_status", details.foundation_status)
            apply_value("subsection_code", details.subsection_code)
            apply_value("organization_type", details.organization_type)
            apply_value("group_exemption_number", details.group_exemption_number)
            apply_value("accounting_method", details.accounting_method)
            apply_value("fiscal_year_end", details.fiscal_year_end)
            apply_value("phone", details.phone)
            apply_value("website_url", details.website)

            apply_value("contributions_grants", details.contributions_grants)
            apply_value("program_service_revenue", details.program_service_revenue)
            apply_value("membership_dues", details.membership_dues)
            apply_value("investment_income", details.investment_income)
            apply_value("other_revenue", details.other_revenue)
            apply_value("total_revenue", details.total_revenue)
            apply_value("total_expenses", details.total_expenses)
            apply_value("net_assets_boy", details.net_assets_boy)
            apply_value("net_assets_eoy", details.net_assets_eoy)
            apply_value("total_assets_boy", details.total_assets_boy)
            apply_value("total_assets_eoy", details.total_assets_eoy)
            apply_value("total_liabilities_boy", details.total_liabilities_boy)
            apply_value("total_liabilities_eoy", details.total_liabilities_eoy)
            apply_value("num_employees", details.num_employees)
            apply_value("num_volunteers", details.num_volunteers)

            row.activity_codes_json = json.dumps(details.activity_codes) if details.activity_codes else None
            row.program_service_json = json.dumps(details.program_services) if details.program_services else None
            row.parsed_at = now
            sx.add(row)

            if not row.id:
                sx.flush()
            if not row.id:
                continue

            # Refresh officer mapping
            sx.exec(delete(Irs990ReturnPerson).where(Irs990ReturnPerson.return_id == row.id))
            seen_keys: set[tuple[int, str, str]] = set()

            for officer in details.officers:
                person = get_or_create_person(sx, officer.name)
                role_key = (person.id, (officer.title or "").strip().upper(), (officer.role or "").strip().upper())
                if role_key in seen_keys:
                    continue
                seen_keys.add(role_key)
                assoc = Irs990ReturnPerson(
                    return_id=row.id,
                    person_id=person.id,
                    role=officer.role or "Officer",
                    title=officer.title,
                    hours_per_week=officer.hours_per_week,
                    hours_related=officer.hours_related,
                    compensation_org=officer.compensation_org,
                    compensation_related=officer.compensation_related,
                    other_compensation=officer.other_compensation,
                    is_current=officer.is_current,
                    is_key_employee=officer.is_key_employee,
                    is_highest_compensated=officer.is_highest_compensated,
                    is_officer=officer.is_officer,
                )
                sx.add(assoc)

            updated += 1

    return updated
