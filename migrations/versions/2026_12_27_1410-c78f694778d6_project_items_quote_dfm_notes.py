"""project items quote dfm notes：材料＋料號改成一行一組、加報價／DFM 日期與備註（1c-4 專案頁改版）。

Revision ID: c78f694778d6
Revises: 7d8fd4d2ee50
Create Date: 2026-12-27 14:10:08.948850+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c78f694778d6'
down_revision: Union[str, Sequence[str], None] = '7d8fd4d2ee50'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# 填了哪個實際日期 → 階段（跟 app/models.py 的 PROJECT_STAGE_BY_ACTUAL 一樣，照流程先後）
# migration 不 import app 的程式：之後程式改了，舊的 migration 還是要能跑
STAGE_BY_ACTUAL = [
    ("quote_actual", "QUOTE"), ("dfm_actual", "DFM"), ("tooling_actual", "TOOLING"),
    ("t1_trial_actual", "T1"), ("t1_sample_actual", "T1"),
    ("t2_trial_actual", "T2"), ("t2_sample_actual", "T2"), ("mp_actual", "MP"),
]


def upgrade() -> None:
    """1. 建 project_items  2. 加新欄位  3. 舊的材料／料號搬過去  4. 依實際日期重算階段  5. 刪舊欄位"""
    op.create_table(
        "project_items",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("project_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("material", sa.String(length=100), nullable=False),
        sa.Column("part_number", sa.String(length=50), nullable=False),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], name="fk_project_items_project_id", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_project_items_project_id", "project_items", ["project_id"], unique=False)
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("notes", sa.Text(), nullable=True))
        batch.add_column(sa.Column("quote_date", sa.Date(), nullable=True))
        batch.add_column(sa.Column("dfm_date", sa.Date(), nullable=True))
        batch.add_column(sa.Column("quote_actual", sa.Date(), nullable=True))
        batch.add_column(sa.Column("dfm_actual", sa.Date(), nullable=True))

    conn = op.get_bind()
    items = sa.table("project_items", sa.column("project_id"), sa.column("position"),
                     sa.column("material"), sa.column("part_number"))
    rows = conn.execute(sa.text(
        "SELECT id, molding, material_1, material_2, part_numbers FROM projects"
    )).mappings().all()
    for r in rows:
        # 舊資料：每個料號配材料 1；雙料再加一行材料 2（配第一個料號）。料號或材料空白就填「未填」
        parts = [x.strip() for x in (r["part_numbers"] or "").splitlines() if x.strip()] or ["未填"]
        m1 = r["material_1"] or "未填"
        new = [(m1, pn) for pn in parts]
        if r["molding"] == "double":
            new.append((r["material_2"] or "未填", parts[0]))
        conn.execute(items.insert(), [
            {"project_id": r["id"], "position": i, "material": m[:100], "part_number": pn[:50]}
            for i, (m, pn) in enumerate(new)
        ])

    # 階段改成自動判斷：依最後填的實際日期重算（都沒填就是詢價）
    cols = ", ".join(c for c, _ in STAGE_BY_ACTUAL)
    for r in conn.execute(sa.text(f"SELECT id, {cols} FROM projects")).mappings().all():
        stage = "RFQ"
        for col, st in STAGE_BY_ACTUAL:
            if r[col] is not None:
                stage = st
        conn.execute(sa.text("UPDATE projects SET stage = :s WHERE id = :i"), {"s": stage, "i": r["id"]})

    with op.batch_alter_table("projects") as batch:
        batch.drop_column("material_1")
        batch.drop_column("material_2")
        batch.drop_column("part_numbers")


def downgrade() -> None:
    """退回上一版（只在開發時用）：材料／料號搬回舊欄位，再刪新表、新欄位。階段不還原。"""
    with op.batch_alter_table("projects") as batch:
        batch.add_column(sa.Column("material_1", sa.String(length=100), nullable=True))
        batch.add_column(sa.Column("material_2", sa.String(length=100), nullable=True))
        batch.add_column(sa.Column("part_numbers", sa.Text(), nullable=True))
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT project_id, material, part_number FROM project_items ORDER BY project_id, position"
    )).all()
    grouped: dict[int, list[tuple[str, str]]] = {}
    for pid, m, pn in rows:
        grouped.setdefault(pid, []).append((m, pn))
    for pid, its in grouped.items():
        materials = list(dict.fromkeys(m for m, _ in its))
        parts = list(dict.fromkeys(pn for _, pn in its))
        conn.execute(
            sa.text("UPDATE projects SET material_1 = :m1, material_2 = :m2, part_numbers = :pn WHERE id = :i"),
            {"m1": materials[0], "m2": materials[1] if len(materials) > 1 else None,
             "pn": "\n".join(parts), "i": pid},
        )
    with op.batch_alter_table("projects") as batch:
        for col in ("dfm_actual", "quote_actual", "dfm_date", "quote_date", "notes"):
            batch.drop_column(col)
    op.drop_index("ix_project_items_project_id", table_name="project_items")
    op.drop_table("project_items")
