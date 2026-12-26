"""baseline：起點，不建任何資料表。

用途：確認 Alembic 能連上資料庫、能記錄版本（會建立 alembic_version 表）。
1b 之後的資料表 migration 都接在這個版本後面。

Revision ID: 1ceee1aae09d
Revises: 
Create Date: 2026-12-26 14:19:16.834237+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1ceee1aae09d'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
