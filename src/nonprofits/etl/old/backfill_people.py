from __future__ import annotations

from typing import Tuple

from sqlalchemy import delete
from sqlmodel import select

from nonprofits.db import make_engine, session_scope
from .load_990n import Irs990N
from .people import get_or_create_person
from nonprofits.models import Irs990NPerson


def backfill_990n_people(batch_size: int = 200) -> Tuple[int, int]:
    """
    Ensure each 990-N filing has a Person link for its principal officer.

    Returns:
        processed: filings examined
        linked: filings with a linked person
    """
    engine = make_engine()
    processed = 0
    linked = 0

    with session_scope(engine) as sx:
        stmt = select(Irs990N).where(Irs990N.officer_name.isnot(None))
        filings = sx.exec(stmt).all()
        for filing in filings:
            processed += 1
            sx.exec(delete(Irs990NPerson).where(Irs990NPerson.filing_id == filing.id))
            officer_name = (filing.officer_name or "").strip()
            if not officer_name:
                continue
            person = get_or_create_person(sx, officer_name)
            sx.add(Irs990NPerson(
                filing_id=filing.id,
                person_id=person.id,
                role="Principal Officer",
            ))
            linked += 1
            if batch_size and (processed % batch_size == 0):
                sx.flush()

    return processed, linked
