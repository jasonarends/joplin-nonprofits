from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Iterable, Optional, Dict

from sqlalchemy import delete
from sqlmodel import select

from nonprofits.db import make_engine, session_scope
from nonprofits.models import Irs990Filing, PersonRole
from nonprofits.etl.load.people import get_or_create_person
from nonprofits.etl.parse.filing import ParsedFiling


def _serialize_program_services(details) -> Optional[str]:
    if not details.program_services:
        return None
    return json_dumps([asdict(ps) for ps in details.program_services])


def _serialize_activity_codes(details) -> Optional[str]:
    if not details.activity_codes:
        return None
    return json_dumps(details.activity_codes)


def json_dumps(value) -> str:
    import json
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def upsert_filings(filings: Iterable[ParsedFiling]) -> Dict[str, int]:
    """
    Insert or update parsed filings and associated person roles.
    """
    engine = make_engine()
    stats = {"inserted": 0, "updated": 0, "skipped": 0, "roles": 0}
    now = datetime.utcnow()

    with session_scope(engine) as session:
        for filing in filings:
            header = filing.header
            details = filing.details

            stmt = select(Irs990Filing).where(
                (Irs990Filing.ein == header.ein)
                & (Irs990Filing.tax_period == header.tax_period)
                & (Irs990Filing.return_type == header.return_type)
            )
            existing = session.exec(stmt).first()
            if existing:
                row = existing
                stats["updated"] += 1
            else:
                row = Irs990Filing(
                    ein=header.ein,
                    tax_period=header.tax_period,
                    return_type=header.return_type,
                    created_at=now,
                )
                stats["inserted"] += 1

            row.tax_period_end = header.tax_period_end
            row.filer_name = header.filer_name
            row.business_name_line2 = header.filer_name_line2
            row.address_line1 = header.address_line1
            row.address_line2 = header.address_line2
            row.city = header.city
            row.state = header.state
            row.postal_code = header.postal_code
            row.phone = details.phone or header.phone
            row.website_url = details.website or header.website
            row.mission_statement = details.mission_statement
            row.primary_exempt_purpose = details.primary_exempt_purpose
            row.ntee_code = details.ntee_code
            row.activity_codes_json = _serialize_activity_codes(details)
            row.program_service_json = _serialize_program_services(details)
            row.foundation_status = details.foundation_status
            row.subsection_code = details.subsection_code
            row.organization_type = details.organization_type
            row.group_exemption_number = details.group_exemption_number
            row.accounting_method = details.accounting_method

            row.total_revenue = details.total_revenue
            row.total_expenses = details.total_expenses
            row.net_assets_boy = details.net_assets_boy
            row.net_assets_eoy = details.net_assets_eoy
            row.total_assets_boy = details.total_assets_boy
            row.total_assets_eoy = details.total_assets_eoy
            row.total_liabilities_boy = details.total_liabilities_boy
            row.total_liabilities_eoy = details.total_liabilities_eoy
            row.contributions_grants = details.contributions_grants
            row.program_service_revenue = details.program_service_revenue
            row.membership_dues = details.membership_dues
            row.investment_income = details.investment_income
            row.other_revenue = details.other_revenue
            row.num_employees = details.num_employees
            row.num_volunteers = details.num_volunteers

            row.return_timestamp = header.return_timestamp
            row.submission_id = header.submission_id
            row.object_id = header.object_id
            row.bundle_label = filing.bundle_label
            row.xml_sha256 = filing.xml_sha256
            row.xml_path = str(filing.xml_path)
            row.updated_at = now
            row.parsed_at = now

            session.add(row)
            session.flush()

            session.exec(
                delete(PersonRole).where(
                    (PersonRole.filing_type == "990") & (PersonRole.filing_id == row.id)
                )
            )

            seen = set()
            for officer in details.officers:
                person = get_or_create_person(session, officer.name)
                role_key = (person.id, officer.title or "", officer.role or "")
                if role_key in seen:
                    continue
                seen.add(role_key)
                session.add(PersonRole(
                    person_id=person.id,
                    filing_type="990",
                    filing_id=row.id,
                    filing_reference=None,
                    ein=row.ein,
                    organization_name=row.filer_name,
                    tax_period=row.tax_period,
                    role=officer.role or ("Officer" if officer.is_officer else None),
                    title=officer.title,
                    hours_per_week=officer.hours_per_week,
                    hours_related=officer.hours_related,
                    compensation_org=officer.compensation_org,
                    compensation_related=officer.compensation_related,
                    other_compensation=officer.other_compensation,
                    is_officer=officer.is_officer,
                    is_director=officer.is_director,
                    is_key_employee=officer.is_key_employee,
                    is_highest_compensated=officer.is_highest_compensated,
                    is_current=officer.is_current,
                    source=filing.bundle_label,
                    created_at=now,
                    updated_at=now,
                ))
                stats["roles"] += 1
    return stats
