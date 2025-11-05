"""add 990n person link table and org views

Revision ID: 6c2c1d29f3c5
Revises: 0d4efd791b7b
Create Date: 2025-11-04 11:20:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


# revision identifiers, used by Alembic.
revision: str = "6c2c1d29f3c5"
down_revision: Union[str, Sequence[str], None] = "0d4efd791b7b"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Create 990-N person link table and organization/person views."""
    op.create_table(
        "irs_990n_person",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("filing_id", sa.Integer(), nullable=False),
        sa.Column("person_id", sa.Integer(), nullable=False),
        sa.Column("role", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.ForeignKeyConstraint(["filing_id"], ["irs_990n_filing.id"]),
        sa.ForeignKeyConstraint(["person_id"], ["person.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("filing_id", "person_id", name="uq_990n_person_unique"),
    )
    op.create_index(op.f("ix_irs_990n_person_filing_id"), "irs_990n_person", ["filing_id"], unique=False)
    op.create_index(op.f("ix_irs_990n_person_person_id"), "irs_990n_person", ["person_id"], unique=False)

    op.execute(
        """
        CREATE VIEW organization_profile AS
        WITH ein_union AS (
            SELECT ein FROM irs_990_return WHERE ein IS NOT NULL
            UNION
            SELECT ein FROM irs_990n_filing WHERE ein IS NOT NULL
            UNION
            SELECT ein FROM organization_bmf WHERE ein IS NOT NULL
        ),
        latest_return AS (
            SELECT r.*
            FROM irs_990_return r
            WHERE r.id = (
                SELECT r2.id
                FROM irs_990_return r2
                WHERE r2.ein = r.ein
                ORDER BY r2.tax_period DESC, r2.return_type DESC, r2.id DESC
                LIMIT 1
            )
        ),
        latest_990n AS (
            SELECT n.*
            FROM irs_990n_filing n
            WHERE n.id = (
                SELECT n2.id
                FROM irs_990n_filing n2
                WHERE n2.ein = n.ein
                ORDER BY n2.tax_year DESC, COALESCE(n2.fy_end, '') DESC, n2.id DESC
                LIMIT 1
            )
        )
        SELECT
            e.ein,
            COALESCE(r.org_legal_name, n.org_name, b.name) AS org_name,
            COALESCE(r.mailing_city, n.city, b.city) AS city,
            COALESCE(r.mailing_state, n.state, b.state) AS state,
            COALESCE(r.mailing_zip, n.zip, b.zip) AS zip,
            r.return_type,
            r.tax_period,
            n.tax_year AS n_tax_year,
            COALESCE(r.mission_statement, r.primary_exempt_purpose) AS mission_statement,
            COALESCE(r.ntee_code, b.ntee_cd) AS ntee_code,
            r.total_revenue,
            r.total_expenses,
            r.net_assets_eoy,
            r.num_employees,
            r.num_volunteers,
            n.website_or_email,
            CASE
                WHEN r.id IS NOT NULL THEN '990'
                WHEN n.id IS NOT NULL THEN '990N'
                ELSE 'BMF'
            END AS primary_source
        FROM ein_union e
        LEFT JOIN latest_return r ON r.ein = e.ein
        LEFT JOIN latest_990n n ON n.ein = e.ein
        LEFT JOIN organization_bmf b ON b.ein = e.ein
        """
    )

    op.execute(
        """
        CREATE VIEW person_organization_roles AS
        SELECT
            p.id AS person_id,
            p.full_name,
            '990' AS filing_type,
            r.ein,
            r.org_legal_name AS organization_name,
            r.tax_period,
            r.return_type,
            rp.role,
            rp.title,
            rp.hours_per_week,
            rp.compensation_org,
            rp.compensation_related,
            rp.other_compensation
        FROM irs_990_return_person rp
        JOIN person p ON p.id = rp.person_id
        JOIN irs_990_return r ON r.id = rp.return_id
        UNION ALL
        SELECT
            p.id AS person_id,
            p.full_name,
            '990N' AS filing_type,
            n.ein,
            n.org_name AS organization_name,
            COALESCE(n.fy_end, CAST(n.tax_year AS TEXT)) AS tax_period,
            '990N' AS return_type,
            np.role,
            NULL AS title,
            NULL AS hours_per_week,
            NULL AS compensation_org,
            NULL AS compensation_related,
            NULL AS other_compensation
        FROM irs_990n_person np
        JOIN person p ON p.id = np.person_id
        JOIN irs_990n_filing n ON n.id = np.filing_id
        """
    )


def downgrade() -> None:
    """Drop created views and tables."""
    op.execute("DROP VIEW IF EXISTS person_organization_roles")
    op.execute("DROP VIEW IF EXISTS organization_profile")
    op.drop_index(op.f("ix_irs_990n_person_person_id"), table_name="irs_990n_person")
    op.drop_index(op.f("ix_irs_990n_person_filing_id"), table_name="irs_990n_person")
    op.drop_table("irs_990n_person")
