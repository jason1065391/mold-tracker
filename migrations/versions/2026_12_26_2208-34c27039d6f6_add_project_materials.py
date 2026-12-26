"""add project materials：專案加預定材料（1c-3，使用者要求：單料一格、雙料兩格）。

Revision ID: 34c27039d6f6
Revises: fbf407edc4e3
Create Date: 2026-12-26 22:08:48.742010+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '34c27039d6f6'
down_revision: Union[str, Sequence[str], None] = 'fbf407edc4e3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """專案加預定材料：單料只用材料 1，雙料才有材料 2。"""
    op.add_column('projects', sa.Column('material_1', sa.String(length=100), nullable=True))
    op.add_column('projects', sa.Column('material_2', sa.String(length=100), nullable=True))


def downgrade() -> None:
    """退回上一版（只在開發時用）。batch：SQLite 刪欄位比較保險。"""
    with op.batch_alter_table('projects') as batch:
        batch.drop_column('material_2')
        batch.drop_column('material_1')
