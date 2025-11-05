"""expand 990 detail schema

Revision ID: 0d4efd791b7b
Revises: 772a0036234c
Create Date: 2025-11-02 11:30:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "0d4efd791b7b"
down_revision: Union[str, Sequence[str], None] = "772a0036234c"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Add detail metadata, officer tables, and indexes."""
    op.add_column("irs_990_return", sa.Column("phone", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("website_url", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("mission_statement", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("primary_exempt_purpose", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("ntee_code", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("activity_codes_json", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("program_service_json", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("foundation_status", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("subsection_code", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("organization_type", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("group_exemption_number", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("accounting_method", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("fiscal_year_end", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
    op.add_column("irs_990_return", sa.Column("net_assets_boy", sa.Float(), nullable=True))
    op.add_column("irs_990_return", sa.Column("total_assets_eoy", sa.Float(), nullable=True))
    op.add_column("irs_990_return", sa.Column("total_assets_boy", sa.Float(), nullable=True))
    op.add_column("irs_990_return", sa.Column("total_liabilities_eoy", sa.Float(), nullable=True))
    op.add_column("irs_990_return", sa.Column("total_liabilities_boy", sa.Float(), nullable=True))
    op.add_column("irs_990_return", sa.Column("contributions_grants", sa.Float(), nullable=True))
    op.add_column("irs_990_return", sa.Column("program_service_revenue", sa.Float(), nullable=True))
    op.add_column("irs_990_return", sa.Column("membership_dues", sa.Float(), nullable=True))
    op.add_column("irs_990_return", sa.Column("investment_income", sa.Float(), nullable=True))
    op.add_column("irs_990_return", sa.Column("other_revenue", sa.Float(), nullable=True))
    op.create_index(op.f("ix_irs_990_return_ntee_code"), "irs_990_return", ["ntee_code"], unique=False)

    op.create_table(
        "person",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("full_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("normalized_full_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("given_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("family_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("normalized_full_name", name="uq_person_normalized_full_name"),
    )
    op.create_index(op.f("ix_person_full_name"), "person", ["full_name"], unique=False)
    op.create_index(op.f("ix_person_normalized_full_name"), "person", ["normalized_full_name"], unique=False)

    op.create_table(
        "irs_990_return_person",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("return_id", sa.Integer(), nullable=False),
        sa.Column("person_id", sa.Integer(), nullable=False),
        sa.Column("role", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("title", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("hours_per_week", sa.Float(), nullable=True),
        sa.Column("hours_related", sa.Float(), nullable=True),
        sa.Column("compensation_org", sa.Float(), nullable=True),
        sa.Column("compensation_related", sa.Float(), nullable=True),
        sa.Column("other_compensation", sa.Float(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=True),
        sa.Column("is_key_employee", sa.Boolean(), nullable=True),
        sa.Column("is_highest_compensated", sa.Boolean(), nullable=True),
        sa.Column("is_officer", sa.Boolean(), nullable=True),
        sa.ForeignKeyConstraint(["person_id"], ["person.id"], ),
        sa.ForeignKeyConstraint(["return_id"], ["irs_990_return.id"], ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("return_id", "person_id", "title", name="uq_return_person_role"),
    )
    op.create_index(op.f("ix_irs_990_return_person_person_id"), "irs_990_return_person", ["person_id"], unique=False)
    op.create_index(op.f("ix_irs_990_return_person_return_id"), "irs_990_return_person", ["return_id"], unique=False)


def downgrade() -> None:
    """Drop added columns and tables."""
    op.drop_index(op.f("ix_irs_990_return_person_return_id"), table_name="irs_990_return_person")
    op.drop_index(op.f("ix_irs_990_return_person_person_id"), table_name="irs_990_return_person")
    op.drop_table("irs_990_return_person")
    op.drop_index(op.f("ix_person_normalized_full_name"), table_name="person")
    op.drop_index(op.f("ix_person_full_name"), table_name="person")
    op.drop_table("person")
    op.drop_index(op.f("ix_irs_990_return_ntee_code"), table_name="irs_990_return")
    op.drop_column("irs_990_return", "other_revenue")
    op.drop_column("irs_990_return", "investment_income")
    op.drop_column("irs_990_return", "membership_dues")
    op.drop_column("irs_990_return", "program_service_revenue")
    op.drop_column("irs_990_return", "contributions_grants")
    op.drop_column("irs_990_return", "total_liabilities_boy")
    op.drop_column("irs_990_return", "total_liabilities_eoy")
    op.drop_column("irs_990_return", "total_assets_boy")
    op.drop_column("irs_990_return", "total_assets_eoy")
    op.drop_column("irs_990_return", "net_assets_boy")
    op.drop_column("irs_990_return", "fiscal_year_end")
    op.drop_column("irs_990_return", "accounting_method")
    op.drop_column("irs_990_return", "group_exemption_number")
    op.drop_column("irs_990_return", "organization_type")
    op.drop_column("irs_990_return", "subsection_code")
    op.drop_column("irs_990_return", "foundation_status")
    op.drop_column("irs_990_return", "program_service_json")
    op.drop_column("irs_990_return", "activity_codes_json")
    op.drop_column("irs_990_return", "ntee_code")
    op.drop_column("irs_990_return", "primary_exempt_purpose")
    op.drop_column("irs_990_return", "mission_statement")
    op.drop_column("irs_990_return", "website_url")
    op.drop_column("irs_990_return", "phone")
