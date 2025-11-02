from __future__ import annotations

from pathlib import Path
from typing import List

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    App configuration.

    Sources:
    - .env file in project root (recommended)
    - Environment variables (e.g., NP_DB_URL, NP_DATA_DIR, NP_ZIP_ALLOWLIST)
    """

    # Database (default: local SQLite file in ./data)
    db_url: str = "sqlite:///./data/nonprofits.db"

    # Data directory for downloads/caches
    data_dir: Path = Path("./data")

    # Region filters (simple starting point)
    city_allowlist: List[str] = ["JOPLIN"]
    state_allowlist: List[str] = ["MO"]

    # Zip codes that match the Joplin area (extend later as needed)
    zip_allowlist: List[str] = ["64801", "64804"]

    model_config = SettingsConfigDict(
        env_prefix="NP_",
        env_file=".env",
        case_sensitive=False,
    )


def get_settings() -> Settings:
    """
    Singleton-style accessor if we later need caching.
    """
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    return settings
