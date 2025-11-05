"""create modular 990 filing tables

Revision ID: 1d8b7d8bf5a5
Revises: 6c2c1d29f3c5
Create Date: 2025-11-04 11:40:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "1d8b7d8bf5a5"
down_revision: Union[str, Sequence[str], None] = "6c2c1d29f3c5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "irs_990_filing",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("ein", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("tax_period", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("tax_period_end", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("return_type", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("filer_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("business_name_line2", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("address_line1", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("address_line2", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("city", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("state", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("postal_code", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("phone", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("website_url", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("mission_statement", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("primary_exempt_purpose", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("ntee_code", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("activity_codes_json", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("program_service_json", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("foundation_status", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("subsection_code", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("organization_type", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("group_exemption_number", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("accounting_method", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("total_revenue", sa.Float(), nullable=True),
        sa.Column("total_expenses", sa.Float(), nullable=True),
        sa.Column("net_assets_boy", sa.Float(), nullable=True),
        sa.Column("net_assets_eoy", sa.Float(), nullable=True),
        sa.Column("total_assets_boy", sa.Float(), nullable=True),
        sa.Column("total_assets_eoy", sa.Float(), nullable=True),
        sa.Column("total_liabilities_boy", sa.Float(), nullable=True),
        sa.Column("total_liabilities_eoy", sa.Float(), nullable=True),
        sa.Column("contributions_grants", sa.Float(), nullable=True),
        sa.Column("program_service_revenue", sa.Float(), nullable=True),
        sa.Column("membership_dues", sa.Float(), nullable=True),
        sa.Column("investment_income", sa.Float(), nullable=True),
        sa.Column("other_revenue", sa.Float(), nullable=True),
        sa.Column("num_employees", sa.Integer(), nullable=True),
        sa.Column("num_volunteers", sa.Integer(), nullable=True),
        sa.Column("return_timestamp", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("submission_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("object_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("bundle_label", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("xml_sha256", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("xml_path", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.Column("parsed_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ein", "tax_period", "return_type", name="uq_irs_990_filing_key"),
    )
    op.create_index(op.f("ix_irs_990_filing_bundle_label"), "irs_990_filing", ["bundle_label"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_city"), "irs_990_filing", ["city"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_ein"), "irs_990_filing", ["ein"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_filer_name"), "irs_990_filing", ["filer_name"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_ntee_code"), "irs_990_filing", ["ntee_code"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_object_id"), "irs_990_filing", ["object_id"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_postal_code"), "irs_990_filing", ["postal_code"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_return_type"), "irs_990_filing", ["return_type"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_state"), "irs_990_filing", ["state"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_submission_id"), "irs_990_filing", ["submission_id"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_tax_period"), "irs_990_filing", ["tax_period"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_tax_period_end"), "irs_990_filing", ["tax_period_end"], unique=False)
    op.create_index(op.f("ix_irs_990_filing_xml_sha256"), "irs_990_filing", ["xml_sha256"], unique=False)

    op.create_table(
        "person_role",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("person_id", sa.Integer(), nullable=False),
        sa.Column("filing_type", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("filing_id", sa.Integer(), nullable=True),
        sa.Column("filing_reference", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("ein", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("organization_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("tax_period", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("role", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("title", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("hours_per_week", sa.Float(), nullable=True),
        sa.Column("hours_related", sa.Float(), nullable=True),
        sa.Column("compensation_org", sa.Float(), nullable=True),
        sa.Column("compensation_related", sa.Float(), nullable=True),
        sa.Column("other_compensation", sa.Float(), nullable=True),
        sa.Column("is_officer", sa.Boolean(), nullable=True),
        sa.Column("is_director", sa.Boolean(), nullable=True),
        sa.Column("is_key_employee", sa.Boolean(), nullable=True),
        sa.Column("is_highest_compensated", sa.Boolean(), nullable=True),
        sa.Column("is_current", sa.Boolean(), nullable=True),
        sa.Column("source", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["filing_id"], ["irs_990_filing.id"]),
        sa.ForeignKeyConstraint(["person_id"], ["person.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("person_id", "filing_type", "filing_id", "role", "title", name="uq_person_role_unique"),
    )
    op.create_index(op.f("ix_person_role_ein"), "person_role", ["ein"], unique=False)
    op.create_index(op.f("ix_person_role_filing_id"), "person_role", ["filing_id"], unique=False)
    op.create_index(op.f("ix_person_role_filing_reference"), "person_role", ["filing_reference"], unique=False)
    op.create_index(op.f("ix_person_role_filing_type"), "person_role", ["filing_type"], unique=False)
    op.create_index(op.f("ix_person_role_person_id"), "person_role", ["person_id"], unique=False)
    op.create_index(op.f("ix_person_role_tax_period"), "person_role", ["tax_period"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_person_role_tax_period"), table_name="person_role")
    op.drop_index(op.f("ix_person_role_person_id"), table_name="person_role")
    op.drop_index(op.f("ix_person_role_filing_type"), table_name="person_role")
    op.drop_index(op.f("ix_person_role_filing_reference"), table_name="person_role")
    op.drop_index(op.f("ix_person_role_filing_id"), table_name="person_role")
    op.drop_index(op.f("ix_person_role_ein"), table_name="person_role")
    op.drop_table("person_role")

    op.drop_index(op.f("ix_irs_990_filing_xml_sha256"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_tax_period_end"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_tax_period"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_submission_id"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_state"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_return_type"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_postal_code"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_object_id"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_ntee_code"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_filer_name"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_ein"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_city"), table_name="irs_990_filing")
    op.drop_index(op.f("ix_irs_990_filing_bundle_label"), table_name="irs_990_filing")
    op.drop_table("irs_990_filing")
