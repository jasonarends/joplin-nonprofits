from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel, UniqueConstraint


class Irs990Return(SQLModel, table=True):
    """
    Minimal 990 return record.

    Uniqueness is (ein, tax_period, return_type).
    We’ll expand this schema as parsing progresses.
    """

    __tablename__ = "irs_990_return"
    __table_args__ = (
        UniqueConstraint("ein", "tax_period", "return_type", name="uq_ein_period_type"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)

    # Identity
    ein: str = Field(index=True, description="Employer Identification Number")
    tax_period: str = Field(index=True, description="Tax period, e.g., 202312")
    return_type: str = Field(index=True, description="990 | 990EZ | 990PF | 990T")

    # Org header fields
    org_legal_name: Optional[str] = Field(default=None)
    mailing_address_line1: Optional[str] = Field(default=None)
    mailing_city: Optional[str] = Field(default=None, index=True)
    mailing_state: Optional[str] = Field(default=None, index=True)
    mailing_zip: Optional[str] = Field(default=None, index=True)
    zip5: Optional[str] = Field(default=None, index=True)

    # Links/Provenance
    xml_url: Optional[str] = Field(default=None)
    pdf_url: Optional[str] = Field(default=None)
    source_bundle: Optional[str] = Field(default=None)
    content_sha256: Optional[str] = Field(default=None)

    # Timestamps
    fetched_at: Optional[datetime] = Field(default=None)
    parsed_at: Optional[datetime] = Field(default=None)

    # Basic financials (nullable; present in some return types)
    total_revenue: Optional[float] = Field(default=None)
    total_expenses: Optional[float] = Field(default=None)
    net_assets_eoy: Optional[float] = Field(default=None)

    # Workforce snapshot (nullable)
    num_employees: Optional[int] = Field(default=None)
    num_volunteers: Optional[int] = Field(default=None)

class EtlRun(SQLModel, table=True):
    """
    One invocation of the sync process.
    """
    __tablename__ = "etl_run"

    id: Optional[int] = Field(default=None, primary_key=True)
    started_at: datetime = Field(default_factory=datetime.utcnow, index=True)
    finished_at: Optional[datetime] = Field(default=None)
    status: str = Field(default="started", description="started|success|failed")
    note: Optional[str] = Field(default=None)


class BundleManifest(SQLModel, table=True):
    """
    Tracks monthly bundles we intend to process (TEOS monthly XML zips).
    """
    __tablename__ = "bundle_manifest"
    __table_args__ = (
        UniqueConstraint("year", "month", name="uq_year_month"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    year: int = Field(index=True)
    month: int = Field(index=True)
    label: str = Field(index=True, description="e.g., 2025-09")
    discovered_at: datetime = Field(default_factory=datetime.utcnow)
    processed: bool = Field(default=False, index=True)
    processed_at: Optional[datetime] = Field(default=None)
    source_url: Optional[str] = Field(default=None, description="TEOS bundle URL (to be filled later)")