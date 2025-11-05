from __future__ import annotations

import re
from datetime import datetime
from typing import Optional, Tuple

from sqlmodel import Session, select

from nonprofits.models import Person


def _normalize_person_name(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "", name.upper())


def _split_person_name(full_name: str) -> Tuple[Optional[str], Optional[str]]:
    parts = [p for p in re.split(r"\s+", full_name.strip()) if p]
    if not parts:
        return None, None
    if len(parts) == 1:
        return parts[0], None
    return parts[0], parts[-1]


def get_or_create_person(session: Session, full_name: str) -> Person:
    norm = _normalize_person_name(full_name)
    person = session.exec(
        select(Person).where(Person.normalized_full_name == norm)
    ).first()
    if person:
        if not person.full_name:
            person.full_name = full_name
        person.updated_at = datetime.utcnow()
        session.add(person)
        return person

    given, family = _split_person_name(full_name)
    person = Person(
        full_name=full_name,
        normalized_full_name=norm,
        given_name=given,
        family_name=family,
    )
    session.add(person)
    session.flush()
    return person
