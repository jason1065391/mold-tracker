"""t2 fai confirm date：T2 樣品也要聯繫人確認 FAI，加 T2 FAI 確認日（預計＋實際）。

Revision ID: d29afaffd229
Revises: fcb8f4e6dc9f
Create Date: 2026-12-27 15:10:31.932747+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'd29afaffd229'
down_revision: Union[str, Sequence[str], None] = 'fcb8f4e6dc9f'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """加 T2 FAI 確認日（預計＋實際）。填了實際日期一樣算修模，所以現有專案階段不用重算。"""
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("fai2_confirm_date", sa.Date(), nullable=True))
        batch.add_column(sa.Column("fai2_confirm_actual", sa.Date(), nullable=True))


def downgrade() -> None:
    """退回上一版：刪掉 T2 FAI 確認日。"""
    with op.batch_alter_table("projects") as batch:
        batch.drop_column("fai2_confirm_actual")
        batch.drop_column("fai2_confirm_date")
