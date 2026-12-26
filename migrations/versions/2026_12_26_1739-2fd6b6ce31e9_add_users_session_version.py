"""add users session_version：登出時讓舊 cookie 失效（1b-3 修正）。

已經存在的使用者預設 0；登入時把這個數字放進 cookie，登出／停用時 +1。

Revision ID: 2fd6b6ce31e9
Revises: 642b87db8861
Create Date: 2026-12-26 17:39:48.993769+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '2fd6b6ce31e9'
down_revision: Union[str, Sequence[str], None] = '642b87db8861'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('users', sa.Column('session_version', sa.Integer(), server_default='0', nullable=False))


def downgrade() -> None:
    op.drop_column('users', 'session_version')
