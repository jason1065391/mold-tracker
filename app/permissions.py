"""權限表（≈ Laravel 的 Gate / Policy）。

為什麼不在每個路由寫「if role in (admin, pm, manager)」：
角色和功能的對應集中在這一張表，要調整權限只改這裡，
而且這張表可以直接跟 docs/ARCHITECTURE.md 第 3 節逐格對照（有測試檢查）。
"""

import enum

from app.models import Role


class Permission(enum.StrEnum):
    MANAGE_USERS = "manage_users"  # 管理使用者帳號
    EDIT_CUSTOMERS = "edit_customers"  # 客戶：新增／修改
    EDIT_PROJECTS = "edit_projects"  # 專案：新增／修改／改階段
    EDIT_TASKS = "edit_tasks"  # 任務：新增／指派／修改
    UPDATE_OWN_TASK = "update_own_task"  # 任務：更新「自己的」任務狀態（1d 還要再檢查是不是自己的）
    VIEW_ALL = "view_all"  # 查看全部資料、首頁
    APPROVE_CR = "approve_cr"  # （v1.1）審核變更請求


_EDITORS = {Role.ADMIN, Role.PM, Role.MANAGER}
_EVERYONE = set(Role)

# 每個權限 → 哪些角色有。對照 ARCHITECTURE.md 第 3 節的表格
PERMISSION_ROLES: dict[Permission, set[Role]] = {
    Permission.MANAGE_USERS: {Role.ADMIN},
    Permission.EDIT_CUSTOMERS: _EDITORS,
    Permission.EDIT_PROJECTS: _EDITORS,
    Permission.EDIT_TASKS: _EDITORS,
    Permission.UPDATE_OWN_TASK: _EDITORS | {Role.ENGINEER},
    Permission.VIEW_ALL: _EVERYONE,
    Permission.APPROVE_CR: {Role.MANAGER},
}


def has_permission(role: str | Role, permission: Permission) -> bool:
    """這個角色有沒有這個權限（≈ Gate::allows）。未知的角色一律沒有權限。"""
    try:
        return Role(role) in PERMISSION_ROLES[permission]
    except ValueError:
        return False


# 這些網址開頭的頁面對沒權限的人「隱藏」：回 404，登入後也不會被導過去
HIDDEN_PATH_PREFIXES: dict[str, Permission] = {
    "/admin": Permission.MANAGE_USERS,
}
