"""customer brand only：客戶只留代碼＋品牌，聯繫人加地址（1c 調整，使用者決定）。

- customers：品牌空白的先用公司名稱補上，品牌改必填，刪掉 name、phone、address（資料會消失，使用者已同意）
- customer_contacts：加 address（寄樣品用）
- 用 batch_alter_table：SQLite（測試）不支援直接刪欄位、改 NOT NULL，batch 會自動「建新表→搬資料→換掉」；PostgreSQL 則直接 ALTER

Revision ID: 5c1e8a7d3b20
Revises: 9327d139f6d9
Create Date: 2026-12-26 22:00:00+08:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '5c1e8a7d3b20'
down_revision: Union[str, Sequence[str], None] = '9327d139f6d9'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """客戶只留品牌；聯繫人加地址。"""
    # 先補資料，再加 NOT NULL，不然已經有空白品牌的資料會讓升級失敗
    op.execute("UPDATE customers SET brand = name WHERE brand IS NULL OR brand = ''")
    with op.batch_alter_table('customers') as batch:
        batch.alter_column('brand', existing_type=sa.String(length=100), nullable=False)
        batch.drop_column('name')
        batch.drop_column('phone')
        batch.drop_column('address')
    with op.batch_alter_table('customer_contacts') as batch:
        batch.add_column(sa.Column('address', sa.String(length=255), nullable=True))


def downgrade() -> None:
    """退回上一版（只在開發時用）。刪掉的公司名稱、電話、地址救不回來，公司名稱先用品牌補。"""
    with op.batch_alter_table('customer_contacts') as batch:
        batch.drop_column('address')
    with op.batch_alter_table('customers') as batch:
        batch.add_column(sa.Column('name', sa.String(length=100), nullable=True))
        batch.add_column(sa.Column('phone', sa.String(length=50), nullable=True))
        batch.add_column(sa.Column('address', sa.String(length=255), nullable=True))
        batch.alter_column('brand', existing_type=sa.String(length=100), nullable=True)
    op.execute("UPDATE customers SET name = brand")
    with op.batch_alter_table('customers') as batch:
        batch.alter_column('name', existing_type=sa.String(length=100), nullable=False)
