"""project stage actual close：專案加 T3 以後階段、實際日期、結案欄位（1c-4）。

Revision ID: 7d8fd4d2ee50
Revises: 34c27039d6f6
Create Date: 2026-12-26 22:51:28.286361+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '7d8fd4d2ee50'
down_revision: Union[str, Sequence[str], None] = '34c27039d6f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


ACTUAL_COLUMNS = ["tooling_actual", "t1_trial_actual", "t1_sample_actual",
                  "t2_trial_actual", "t2_sample_actual", "mp_actual"]
OLD_STAGES = "stage IN ('RFQ', 'QUOTE', 'DFM', 'TOOLING', 'T1', 'T2', 'MP')"
NEW_STAGES = "stage IN ('RFQ', 'QUOTE', 'DFM', 'TOOLING', 'T1', 'T2', 'T3', 'MP')"


def upgrade() -> None:
    """加 T3 以後階段、6 個實際日期、結案原因與時間。

    autogenerate 不會發現 CHECK 限制改了，所以階段限制是手寫的：先刪舊的再建新的。
    batch：SQLite 不能直接改限制，會自動「建新表→搬資料→換名字」；PostgreSQL 就直接 ALTER。
    """
    with op.batch_alter_table("projects") as batch:
        for col in ACTUAL_COLUMNS:
            batch.add_column(sa.Column(col, sa.Date(), nullable=True))
        batch.add_column(sa.Column("closed_reason", sa.String(length=200), nullable=True))
        batch.add_column(sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True))
        batch.drop_constraint("ck_projects_stage", type_="check")
        batch.create_check_constraint("ck_projects_stage", NEW_STAGES)


def downgrade() -> None:
    """退回上一版（只在開發時用）。T3 的專案會先改回 T2，不然舊的限制建不起來。"""
    op.execute("UPDATE projects SET stage = 'T2' WHERE stage = 'T3'")
    with op.batch_alter_table("projects") as batch:
        batch.drop_constraint("ck_projects_stage", type_="check")
        batch.create_check_constraint("ck_projects_stage", OLD_STAGES)
        batch.drop_column("closed_at")
        batch.drop_column("closed_reason")
        for col in reversed(ACTUAL_COLUMNS):
            batch.drop_column(col)
