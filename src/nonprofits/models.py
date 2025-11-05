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
    phone: Optional[str] = Field(default=None)
    website_url: Optional[str] = Field(default=None)

    mission_statement: Optional[str] = Field(default=None)
    primary_exempt_purpose: Optional[str] = Field(default=None)
    ntee_code: Optional[str] = Field(default=None, index=True)
    activity_codes_json: Optional[str] = Field(default=None, description="JSON array of activity codes")
    program_service_json: Optional[str] = Field(default=None, description="JSON array of program service summaries")
    foundation_status: Optional[str] = Field(default=None)
    subsection_code: Optional[str] = Field(default=None)
    organization_type: Optional[str] = Field(default=None)
    group_exemption_number: Optional[str] = Field(default=None)
    accounting_method: Optional[str] = Field(default=None)
    fiscal_year_end: Optional[str] = Field(default=None)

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
    net_assets_boy: Optional[float] = Field(default=None)
    total_assets_eoy: Optional[float] = Field(default=None)
    total_assets_boy: Optional[float] = Field(default=None)
    total_liabilities_eoy: Optional[float] = Field(default=None)
    total_liabilities_boy: Optional[float] = Field(default=None)
    contributions_grants: Optional[float] = Field(default=None)
    program_service_revenue: Optional[float] = Field(default=None)
    membership_dues: Optional[float] = Field(default=None)
    investment_income: Optional[float] = Field(default=None)
    other_revenue: Optional[float] = Field(default=None)

    # Workforce snapshot (nullable)
    num_employees: Optional[int] = Field(default=None)
    num_volunteers: Optional[int] = Field(default=None)


class Person(SQLModel, table=True):
    """
    Normalized individual tracked across filings.
    """

    __tablename__ = "person"
    __table_args__ = (
        UniqueConstraint("normalized_full_name", name="uq_person_normalized_full_name"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    full_name: str = Field(index=True)
    normalized_full_name: str = Field(index=True)
    given_name: Optional[str] = Field(default=None)
    family_name: Optional[str] = Field(default=None)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class Irs990ReturnPerson(SQLModel, table=True):
    """
    Link between a filing and the people disclosed (officers, directors, etc.).
    """

    __tablename__ = "irs_990_return_person"
    __table_args__ = (
        UniqueConstraint("return_id", "person_id", "title", name="uq_return_person_role"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    return_id: int = Field(foreign_key="irs_990_return.id", index=True)
    person_id: int = Field(foreign_key="person.id", index=True)
    role: Optional[str] = Field(default=None, description="Officer | Trustee | Key Employee | Other")
    title: Optional[str] = Field(default=None)
    hours_per_week: Optional[float] = Field(default=None)
    hours_related: Optional[float] = Field(default=None)
    compensation_org: Optional[float] = Field(default=None)
    compensation_related: Optional[float] = Field(default=None)
    other_compensation: Optional[float] = Field(default=None)
    is_current: Optional[bool] = Field(default=None)
    is_key_employee: Optional[bool] = Field(default=None)
    is_highest_compensated: Optional[bool] = Field(default=None)
    is_officer: Optional[bool] = Field(default=None)


class Irs990NPerson(SQLModel, table=True):
    """
    Link between a 990-N filing and the reported principal officer.
    """

    __tablename__ = "irs_990n_person"
    __table_args__ = (
        UniqueConstraint("filing_id", "person_id", name="uq_990n_person_unique"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    filing_id: int = Field(foreign_key="irs_990n_filing.id", index=True)
    person_id: int = Field(foreign_key="person.id", index=True)
    role: Optional[str] = Field(default="Principal Officer")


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


class Irs990Filing(SQLModel, table=True):
    """
    Canonical 990-series filing parsed from TEOS XML.
    """

    __tablename__ = "irs_990_filing"
    __table_args__ = (
        UniqueConstraint("ein", "tax_period", "return_type", name="uq_irs_990_filing_key"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    ein: str = Field(index=True)
    tax_period: str = Field(index=True, description="YYYYMM identifier")
    tax_period_end: Optional[str] = Field(default=None, index=True, description="Raw TaxPeriodEndDt value")
    return_type: str = Field(index=True, description="990 | 990EZ | 990PF | 990T")

    filer_name: Optional[str] = Field(default=None, index=True)
    business_name_line2: Optional[str] = Field(default=None)
    address_line1: Optional[str] = Field(default=None)
    address_line2: Optional[str] = Field(default=None)
    city: Optional[str] = Field(default=None, index=True)
    state: Optional[str] = Field(default=None, index=True)
    postal_code: Optional[str] = Field(default=None, index=True)
    phone: Optional[str] = Field(default=None)
    website_url: Optional[str] = Field(default=None)

    mission_statement: Optional[str] = Field(default=None)
    primary_exempt_purpose: Optional[str] = Field(default=None)
    ntee_code: Optional[str] = Field(default=None, index=True)
    activity_codes_json: Optional[str] = Field(default=None, description="JSON array of activity codes")
    program_service_json: Optional[str] = Field(default=None, description="JSON array of program service summaries")
    foundation_status: Optional[str] = Field(default=None)
    subsection_code: Optional[str] = Field(default=None)
    organization_type: Optional[str] = Field(default=None)
    group_exemption_number: Optional[str] = Field(default=None)
    accounting_method: Optional[str] = Field(default=None)

    total_revenue: Optional[float] = Field(default=None)
    total_expenses: Optional[float] = Field(default=None)
    net_assets_boy: Optional[float] = Field(default=None)
    net_assets_eoy: Optional[float] = Field(default=None)
    total_assets_boy: Optional[float] = Field(default=None)
    total_assets_eoy: Optional[float] = Field(default=None)
    total_liabilities_boy: Optional[float] = Field(default=None)
    total_liabilities_eoy: Optional[float] = Field(default=None)
    contributions_grants: Optional[float] = Field(default=None)
    program_service_revenue: Optional[float] = Field(default=None)
    membership_dues: Optional[float] = Field(default=None)
    investment_income: Optional[float] = Field(default=None)
    other_revenue: Optional[float] = Field(default=None)
    num_employees: Optional[int] = Field(default=None)
    num_volunteers: Optional[int] = Field(default=None)

    return_timestamp: Optional[str] = Field(default=None, description="ReturnTs value")
    submission_id: Optional[str] = Field(default=None, index=True)
    object_id: Optional[str] = Field(default=None, index=True)

    bundle_label: Optional[str] = Field(default=None, index=True)
    xml_sha256: Optional[str] = Field(default=None, index=True)
    xml_path: Optional[str] = Field(default=None, description="Path to cached XML")

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)
    parsed_at: Optional[datetime] = Field(default=None, description="Last parsed timestamp")


class PersonRole(SQLModel, table=True):
    """
    Unified association between a person and an organization filing (990, 990-N, etc.).
    """

    __tablename__ = "person_role"
    __table_args__ = (
        UniqueConstraint("person_id", "filing_type", "filing_id", "role", "title", name="uq_person_role_unique"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    person_id: int = Field(foreign_key="person.id", index=True)
    filing_type: str = Field(index=True, description="990 | 990N | other identifier")
    filing_id: Optional[int] = Field(default=None, index=True)
    filing_reference: Optional[str] = Field(default=None, index=True, description="External identifier for non-relational filings")

    ein: Optional[str] = Field(default=None, index=True)
    organization_name: Optional[str] = Field(default=None, index=True)
    tax_period: Optional[str] = Field(default=None, index=True)

    role: Optional[str] = Field(default=None)
    title: Optional[str] = Field(default=None)
    hours_per_week: Optional[float] = Field(default=None)
    hours_related: Optional[float] = Field(default=None)
    compensation_org: Optional[float] = Field(default=None)
    compensation_related: Optional[float] = Field(default=None)
    other_compensation: Optional[float] = Field(default=None)
    is_officer: Optional[bool] = Field(default=None)
    is_director: Optional[bool] = Field(default=None)
    is_key_employee: Optional[bool] = Field(default=None)
    is_highest_compensated: Optional[bool] = Field(default=None)
    is_current: Optional[bool] = Field(default=None)
    source: Optional[str] = Field(default=None, description="Bundle label or origin identifier")

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


class Irs990NFiling(SQLModel, table=True):
    """
    990-N e-Postcard filing (bulk download).
    """

    __tablename__ = "irs_990n_filing"
    __table_args__ = (
        UniqueConstraint("ein", "tax_year", "fy_end", name="uq_irs_990n_filing_key"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    ein: Optional[str] = Field(default=None, index=True)
    org_name: Optional[str] = Field(default=None, index=True)
    city: Optional[str] = Field(default=None, index=True)
    state: Optional[str] = Field(default=None, index=True)
    zip: Optional[str] = Field(default=None, index=True)
    tax_year: Optional[int] = Field(default=None, index=True)
    fy_start: Optional[str] = Field(default=None)
    fy_end: Optional[str] = Field(default=None)
    receipt_date: Optional[str] = Field(default=None)
    website_or_email: Optional[str] = Field(default=None)
    officer_name: Optional[str] = Field(default=None)
    source_url: Optional[str] = Field(default=None)
    raw_json: Optional[str] = Field(default=None)
    ingested_at: datetime = Field(default_factory=datetime.utcnow)
