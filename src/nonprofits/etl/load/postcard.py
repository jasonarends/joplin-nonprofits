from __future__ import annotations

from datetime import datetime
from typing import Iterable, Dict

from sqlalchemy import delete
from sqlmodel import select

from nonprofits.db import make_engine, session_scope
from nonprofits.etl.load.filters import region_allows_geo
from nonprofits.etl.load.people import get_or_create_person
from nonprofits.etl.parse.postcard import PostcardRecord
from nonprofits.models import Irs990NFiling, PersonRole


def upsert_postcards(records: Iterable[PostcardRecord], source_url: str, enforce_region: bool = True) -> Dict[str, int]:
    engine = make_engine()
    stats = {"inserted": 0, "updated": 0, "roles": 0, "skipped": 0}
    now = datetime.utcnow()

    with session_scope(engine) as session:
        for record in records:
            if enforce_region and not region_allows_geo(record.address_city, record.address_state, record.address_zip):
                stats["skipped"] += 1
                continue

            stmt = select(Irs990NFiling).where(
                (Irs990NFiling.ein == record.ein)
                & (Irs990NFiling.tax_year == record.tax_year)
                & (Irs990NFiling.fy_end == record.fy_end)
            )
            existing = session.exec(stmt).first()
            if existing:
                row = existing
                stats["updated"] += 1
            else:
                row = Irs990NFiling(
                    ein=record.ein,
                    tax_year=record.tax_year,
                    fy_end=record.fy_end,
                    ingested_at=now,
                )
                stats["inserted"] += 1

            row.org_name = record.org_name
            row.city = record.address_city
            row.state = record.address_state
            row.zip = record.address_zip
            row.fy_start = record.fy_start
            row.receipt_date = record.receipt_date
            row.website_or_email = record.website_or_email
            row.officer_name = record.officer_name
            row.source_url = source_url
            row.raw_json = record.as_json()
            row.ingested_at = now

            session.add(row)
            session.flush()

            session.exec(
                delete(PersonRole).where(
                    (PersonRole.filing_type == "990N") & (PersonRole.filing_reference == f"990N:{row.id}")
                )
            )

            if record.officer_name:
                person = get_or_create_person(session, record.officer_name)
                session.add(PersonRole(
                    person_id=person.id,
                    filing_type="990N",
                    filing_id=None,
                    filing_reference=f"990N:{row.id}",
                    ein=row.ein,
                    organization_name=row.org_name,
                    tax_period=str(row.tax_year) if record.tax_year else None,
                    role="Principal Officer",
                    title=None,
                    hours_per_week=None,
                    hours_related=None,
                    compensation_org=None,
                    compensation_related=None,
                    other_compensation=None,
                    is_officer=True,
                    is_director=None,
                    is_key_employee=None,
                    is_highest_compensated=None,
                    is_current=None,
                    source=source_url,
                    created_at=now,
                    updated_at=now,
                ))
                stats["roles"] += 1

    return stats
