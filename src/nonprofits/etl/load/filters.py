from __future__ import annotations

from typing import Optional

from nonprofits.config import get_settings
from nonprofits.etl.parse.headers import Header990


def region_allows_geo(city: Optional[str], state: Optional[str], postal_code: Optional[str]) -> bool:
    """
    Restrict filings to the configured city/state/zip allowlists.
    Mirrors the legacy behaviour.
    """
    settings = get_settings()
    if postal_code:
        z5 = postal_code.strip()[:5]
        if settings.zip_allowlist and z5 in settings.zip_allowlist:
            return True
    if city and state:
        city_up = city.strip().upper()
        state_up = state.strip().upper()
        if settings.city_allowlist and settings.state_allowlist:
            if city_up in (c.upper() for c in settings.city_allowlist) and state_up in (s.upper() for s in settings.state_allowlist):
                return True
    return False


def region_allows(header: Header990) -> bool:
    return region_allows_geo(header.city, header.state, header.postal_code)
