"""six stages and confirm dates：階段改成使用者的 6 步驟、加圖面提供／DFM 確認／FAI 確認／承認樣品簽核日期（1c-4）。

Revision ID: fcb8f4e6dc9f
Revises: c78f694778d6
Create Date: 2026-12-27 14:55:05.852128+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'fcb8f4e6dc9f'
down_revision: Union[str, Sequence[str], None] = 'c78f694778d6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


NEW_DATES = ["drawing", "dfm_confirm", "fai_confirm", "approval"]
OLD_CHECK = "stage IN ('RFQ', 'QUOTE', 'DFM', 'TOOLING', 'T1', 'T2', 'T3', 'MP')"
NEW_CHECK = "stage IN ('REQ', 'DESIGN', 'TOOLING', 'TRIAL', 'REWORK', 'MP')"
# 填了哪個實際日期 → 新階段（跟 app/models.py 的 PROJECT_STAGE_BY_ACTUAL 一樣，照流程先後）
STAGE_BY_ACTUAL = [
    ("dfm_actual", "DESIGN"), ("dfm_confirm_actual", "DESIGN"), ("tooling_actual", "TOOLING"),
    ("t1_trial_actual", "TRIAL"), ("t1_sample_actual", "TRIAL"), ("fai_confirm_actual", "TRIAL"),
    ("t2_trial_actual", "REWORK"), ("t2_sample_actual", "REWORK"),
    ("approval_actual", "MP"), ("mp_actual", "MP"),
]
# 退回上一版時，新階段對應回舊階段
NEW_TO_OLD = {"REQ": "RFQ", "DESIGN": "DFM", "TOOLING": "TOOLING", "TRIAL": "T1", "REWORK": "T2", "MP": "MP"}


def upgrade() -> None:
    """1. 加 4 組預計／實際日期  2. 換階段限制  3. 依實際日期重算階段  4. 預設值改 REQ

    階段的值全部換掉，所以要先拿掉舊限制、改完資料再建新限制。
    """
    with op.batch_alter_table("projects") as batch:
        for name in NEW_DATES:
            batch.add_column(sa.Column(f"{name}_date", sa.Date(), nullable=True))
            batch.add_column(sa.Column(f"{name}_actual", sa.Date(), nullable=True))
        batch.drop_constraint("ck_projects_stage", type_="check")

    conn = op.get_bind()
    cols = ", ".join(c for c, _ in STAGE_BY_ACTUAL)
    for r in conn.execute(sa.text(f"SELECT id, {cols} FROM projects")).mappings().all():
        stage = "REQ"
        for col, st in STAGE_BY_ACTUAL:
            if r[col] is not None:
                stage = st
        conn.execute(sa.text("UPDATE projects SET stage = :s WHERE id = :i"), {"s": stage, "i": r["id"]})

    with op.batch_alter_table("projects") as batch:
        batch.alter_column("stage", existing_type=sa.String(length=10), server_default="REQ")
        batch.create_check_constraint("ck_projects_stage", NEW_CHECK)


def downgrade() -> None:
    """退回上一版（只在開發時用）：階段對應回舊的值，再刪新日期。"""
    with op.batch_alter_table("projects") as batch:
        batch.drop_constraint("ck_projects_stage", type_="check")
    conn = op.get_bind()
    for new, old in NEW_TO_OLD.items():
        conn.execute(sa.text("UPDATE projects SET stage = :o WHERE stage = :n"), {"o": old, "n": new})
    with op.batch_alter_table("projects") as batch:
        batch.alter_column("stage", existing_type=sa.String(length=10), server_default="RFQ")
        batch.create_check_constraint("ck_projects_stage", OLD_CHECK)
        for name in reversed(NEW_DATES):
            batch.drop_column(f"{name}_actual")
            batch.drop_column(f"{name}_date")
