"""create customers：客戶表（1c-1）。

手動調整：
- 預設值改用 sa.true()／sa.func.now()（autogenerate 用 SQLite 產生的 1、CURRENT_TIMESTAMP 在 PostgreSQL 不能用，同 1b-1）
- 唯一限制取名 uq_customers_code，之後要改比較好找

Revision ID: 2db3fcc30fea
Revises: 7f5818dbaa28
Create Date: 2026-12-26 20:26:56.120326+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '2db3fcc30fea'
down_revision: Union[str, Sequence[str], None] = '7f5818dbaa28'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """建立 customers 表。"""
    op.create_table('customers',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('code', sa.String(length=20), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('brand', sa.String(length=100), nullable=True),
    sa.Column('phone', sa.String(length=50), nullable=True),
    sa.Column('address', sa.String(length=255), nullable=True),
    sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('code', name='uq_customers_code')
    )


def downgrade() -> None:
    """刪除 customers 表（只在開發時退版本用）。"""
    op.drop_table('customers')
