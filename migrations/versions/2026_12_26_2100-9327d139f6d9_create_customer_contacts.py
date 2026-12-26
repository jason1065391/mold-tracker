"""create customer_contacts：客戶聯絡人表（1c-2）。

手動調整：
- 預設值改用 sa.true()／sa.func.now()（SQLite 產生的 1、CURRENT_TIMESTAMP 在 PostgreSQL 不能用，同 1c-1）
- 外鍵取名 fk_customer_contacts_customer_id

Revision ID: 9327d139f6d9
Revises: 2db3fcc30fea
Create Date: 2026-12-26 21:00:24.871512+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9327d139f6d9'
down_revision: Union[str, Sequence[str], None] = '2db3fcc30fea'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """建立 customer_contacts 表。"""
    op.create_table('customer_contacts',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('customer_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('title', sa.String(length=20), nullable=False),
    sa.Column('phone', sa.String(length=50), nullable=True),
    sa.Column('email', sa.String(length=255), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.CheckConstraint("title IN ('engineer', 'sales', 'purchasing', 'manager', 'finance', 'other')", name='ck_customer_contacts_title'),
    sa.ForeignKeyConstraint(['customer_id'], ['customers.id'], name='fk_customer_contacts_customer_id'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_customer_contacts_customer_id', 'customer_contacts', ['customer_id'], unique=False)


def downgrade() -> None:
    """刪除 customer_contacts 表（只在開發時退版本用）。"""
    op.drop_index('ix_customer_contacts_customer_id', table_name='customer_contacts')
    op.drop_table('customer_contacts')
