"""create projects：模具專案表（1c-3）。

手動調整：
- created_at／updated_at 預設值改用 sa.func.now()（同 1c-1）
- 唯一限制、外鍵取名，之後要改比較好找

Revision ID: fbf407edc4e3
Revises: 5c1e8a7d3b20
Create Date: 2026-12-26 21:37:41.932318+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fbf407edc4e3'
down_revision: Union[str, Sequence[str], None] = '5c1e8a7d3b20'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """建立 projects 表。"""
    op.create_table('projects',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=20), nullable=False),
    sa.Column('name', sa.String(length=200), nullable=False),
    sa.Column('customer_id', sa.Integer(), nullable=False),
    sa.Column('contact_id', sa.Integer(), nullable=True),
    sa.Column('pm_id', sa.Integer(), nullable=False),
    sa.Column('part_numbers', sa.Text(), nullable=True),
    sa.Column('molding', sa.String(length=10), server_default='single', nullable=False),
    sa.Column('stage', sa.String(length=10), server_default='RFQ', nullable=False),
    sa.Column('status', sa.String(length=10), server_default='active', nullable=False),
    sa.Column('inquiry_date', sa.Date(), nullable=False),
    sa.Column('tooling_date', sa.Date(), nullable=True),
    sa.Column('t1_trial_date', sa.Date(), nullable=True),
    sa.Column('t1_sample_date', sa.Date(), nullable=True),
    sa.Column('t2_trial_date', sa.Date(), nullable=True),
    sa.Column('t2_sample_date', sa.Date(), nullable=True),
    sa.Column('mp_date', sa.Date(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.CheckConstraint("molding IN ('single', 'double')", name='ck_projects_molding'),
    sa.CheckConstraint("stage IN ('RFQ', 'QUOTE', 'DFM', 'TOOLING', 'T1', 'T2', 'MP')", name='ck_projects_stage'),
    sa.CheckConstraint("status IN ('active', 'closed')", name='ck_projects_status'),
    sa.ForeignKeyConstraint(['contact_id'], ['customer_contacts.id'], name='fk_projects_contact_id'),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name='fk_projects_customer_id'),
    sa.ForeignKeyConstraint(['pm_id'], ['users.id'], name='fk_projects_pm_id'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code', name='uq_projects_code')
    )
    op.create_index('ix_projects_customer_id', 'projects', ['customer_id'], unique=False)
    op.create_index('ix_projects_pm_id', 'projects', ['pm_id'], unique=False)
    op.create_index('ix_projects_stage', 'projects', ['stage'], unique=False)


def downgrade() -> None:
    """刪除 projects 表（只在開發時退版本用）。"""
    op.drop_index('ix_projects_stage', table_name='projects')
    op.drop_index('ix_projects_pm_id', table_name='projects')
    op.drop_index('ix_projects_customer_id', table_name='projects')
    op.drop_table('projects')
