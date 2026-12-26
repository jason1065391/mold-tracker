"""create users：建立使用者資料表（1b-1）。

由 autogenerate 產生後手動調整：
- is_active 預設值改用 sa.true()：會依資料庫產生 TRUE（PostgreSQL）或 1（SQLite），
  原本的字串 'true' 在 SQLite 會被存成文字
- 時間預設值改用 sa.func.now()：PostgreSQL 產生 now()、SQLite 產生 CURRENT_TIMESTAMP，
  原本寫死的 now() 在 SQLite 不存在

Revision ID: 642b87db8861
Revises: 1ceee1aae09d
Create Date: 2026-12-26 16:40:24.145893+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '642b87db8861'
down_revision: Union[str, Sequence[str], None] = '1ceee1aae09d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'users',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('name', sa.String(length=100), nullable=False),
        sa.Column('password_hash', sa.String(length=255), nullable=False),
        sa.Column('role', sa.String(length=20), nullable=False),
        sa.Column('is_active', sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("role IN ('admin', 'pm', 'manager', 'engineer', 'boss')", name='ck_users_role'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('email'),
    )


def downgrade() -> None:
    op.drop_table('users')
