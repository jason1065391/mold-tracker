"""把稽核紀錄的內容（JSON）轉成看得懂的中文，給稽核紀錄頁用。

資料庫照原樣存（欄位代碼、英文值），只在顯示時翻譯：
- 新增：列出有填的欄位，例如「名稱：上蓋」
- 修改：列出有改的欄位，例如「階段：需求確認 → 試模」
- 對照表沒有的欄位就顯示原本的代碼，不會因為以後加了欄位就整頁壞掉
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    PROJECT_ACTUAL_FIELDS, PROJECT_DATE_FIELDS, AuditLog, Customer, CustomerContact,
    JobTitle, Molding, Project, Role, Stage, User,
)

EMPTY = "（空）"

# 欄位代碼 → 中文名稱
FIELD_LABELS: dict[str, str] = {
    "email": "Email", "name": "名稱", "role": "角色", "is_active": "狀態",
    "code": "代碼", "brand": "品牌",
    "customer_id": "品牌", "title": "職位", "phone": "電話", "address": "地址",
    "contact_id": "聯繫人", "pm_id": "PM", "molding": "成型方式", "items": "材料／料號",
    "notes": "備註", "stage": "階段", "status": "狀態", "closed_reason": "結案原因",
    "reason": "原因",
    # 1c-4 改版前的欄位（舊紀錄才有）
    "material_1": "材料 1", "material_2": "材料 2", "part_numbers": "料號",
}
FIELD_LABELS.update({f: f"預計{label}" for f, label in PROJECT_DATE_FIELDS})
FIELD_LABELS["inquiry_date"] = "詢價日"  # 詢價日只有一個，不分預計／實際
FIELD_LABELS.update({a: f"實際{label}" for _, a, label in PROJECT_ACTUAL_FIELDS})

# 舊版的階段代碼（1c-4 改成 6 步驟之前），舊紀錄還看得懂
OLD_STAGE_LABELS = {"RFQ": "詢價", "QUOTE": "報價", "DFM": "DFM", "T1": "T1 試模", "T2": "T2 試模", "T3": "T3 以後"}
REASON_LABELS = {
    "unknown_user": "帳號不存在", "bad_password": "密碼錯誤", "inactive": "帳號已停用",
    "idle": "閒置太久", "absolute": "登入超過時間上限",
}
STATUS_LABELS = {"active": "進行中", "closed": "結案"}
TARGET_LABELS = {"user": "使用者", "customer": "品牌", "customer_contact": "聯繫人", "project": "專案"}


def _enum_label(enum_cls, value: str) -> str:
    try:
        return enum_cls(value).label
    except ValueError:
        return value


class AuditFormatter:
    """一次把整頁紀錄會用到的品牌、聯繫人、PM 名稱查出來（避免每筆都查一次資料庫）。"""

    def __init__(self, db: Session, logs: list[AuditLog]):
        ids: dict[str, set[int]] = {"customer_id": set(), "contact_id": set(), "pm_id": set()}
        for log in logs:
            for data in (log.before, log.after):
                for key in ids:
                    if isinstance(data, dict) and isinstance(data.get(key), int):
                        ids[key].add(data[key])
        self.names: dict[str, dict[int, str]] = {
            "customer_id": self._lookup(db, Customer.id, Customer.brand, ids["customer_id"]),
            "contact_id": self._lookup(db, CustomerContact.id, CustomerContact.name, ids["contact_id"]),
            "pm_id": self._lookup(db, User.id, User.name, ids["pm_id"]),
        }
        # 對象（例如登入、停用這種內容裡沒有名字的紀錄）也查出名稱
        targets: dict[str, set[int]] = {}
        for log in logs:
            if log.target_type and log.target_id is not None:
                targets.setdefault(log.target_type, set()).add(log.target_id)
        cols = {"user": (User.id, User.name), "customer": (Customer.id, Customer.brand),
                "customer_contact": (CustomerContact.id, CustomerContact.name), "project": (Project.id, Project.code)}
        self.target_names: dict[str, dict[int, str]] = {
            t: self._lookup(db, *cols[t], ids_) for t, ids_ in targets.items() if t in cols
        }

    @staticmethod
    def _lookup(db: Session, id_col, name_col, ids: set[int]) -> dict[int, str]:
        if not ids:
            return {}
        return dict(db.execute(select(id_col, name_col).where(id_col.in_(ids))).all())

    def value(self, key: str, v: Any) -> str:
        """單一個值轉成中文。"""
        if v is None or v == "" or v == []:
            return EMPTY
        if key in self.names:
            return self.names[key].get(v, f"#{v}")
        if key == "is_active":
            return "啟用" if v else "停用"
        if key == "role":
            return _enum_label(Role, v)
        if key == "title":
            return _enum_label(JobTitle, v)
        if key == "molding":
            return _enum_label(Molding, v)
        if key == "stage":
            return OLD_STAGE_LABELS.get(v) or _enum_label(Stage, v)
        if key == "status":
            return STATUS_LABELS.get(v, v)
        if key == "reason":
            return REASON_LABELS.get(v, v)
        if isinstance(v, list):
            return "、".join(str(x) for x in v)
        return str(v)

    def lines(self, before: dict | None, after: dict | None) -> list[str]:
        """一筆紀錄的內容 → 幾行中文。"""
        before, after = before or {}, after or {}
        out = []
        for key in list(dict.fromkeys([*after, *before])):  # 保留順序、不重複
            label = FIELD_LABELS.get(key, key)
            if key in before and key in after:
                if before[key] == after[key]:
                    continue
                out.append(f"{label}：{self.value(key, before[key])} → {self.value(key, after[key])}")
            elif key in after:
                if after[key] in (None, "", []):
                    continue  # 新增時沒填的欄位就不列
                out.append(f"{label}：{self.value(key, after[key])}")
            else:
                out.append(f"{label}：{self.value(key, before[key])}（原本）")
        return out

    def target(self, log: AuditLog) -> str:
        """對象：「專案 P2026-002」比「project #2」好懂。用現在的名稱；查不到（例如已刪除）才用 #id。"""
        if not log.target_type:
            return "—"
        label = TARGET_LABELS.get(log.target_type, log.target_type)
        name = self.target_names.get(log.target_type, {}).get(log.target_id)
        return f"{label} {name}" if name else f"{label} #{log.target_id}"
