"""管理指令（≈ Laravel 的 artisan 自訂指令）。

用法：
    uv run python -m app.cli create-admin
    uv run python -m app.cli reset-password --email admin@example.com   # 管理員自己忘記密碼時

系統剛建好時沒有任何帳號、沒人能登入，所以第一個管理員要用指令建立。
密碼用 getpass 輸入：畫面上不顯示、也不會留在 shell 的歷史紀錄裡。
"""

import argparse
import getpass
import sys

from app.audit import USER_CREATE, USER_PASSWORD_RESET, user_snapshot
from app.config import Settings
from app.db import SessionLocal, init_engine
from app.models import AuditLog, Role
from app.users import UserError, create_user, get_user_by_email, reset_password


def _ask(prompt: str) -> str:
    value = input(prompt).strip()
    if not value:
        print("不能空白", file=sys.stderr)
        sys.exit(1)
    return value


def create_admin(args: argparse.Namespace) -> int:
    email = args.email or _ask("email：")
    name = args.name or _ask("姓名：")
    password = getpass.getpass("密碼（畫面不會顯示）：")
    if password != getpass.getpass("再輸入一次密碼："):
        print("兩次密碼不一樣，沒有建立帳號", file=sys.stderr)
        return 1

    init_engine(Settings().sqlalchemy_url())
    with SessionLocal() as db:
        try:
            user = create_user(db, email=email, name=name, password=password, role=Role.ADMIN)
        except UserError as exc:
            print(f"建立失敗：{exc}", file=sys.stderr)
            return 1
        # 指令沒有網頁請求，稽核紀錄的 IP 記成 cli
        db.add(AuditLog(actor_id=None, action=USER_CREATE, target_type="user", target_id=user.id,
                        after={**user_snapshot(user), "via": "cli"}, ip="cli"))
        db.commit()
        print(f"已建立管理員：{user.email}（id={user.id}）")
    return 0


def reset_password_cmd(args: argparse.Namespace) -> int:
    """在伺服器上直接重設密碼。給「唯一的管理員忘記密碼、沒人能從網頁幫他改」的情況用。"""
    email = args.email or _ask("email：")
    password = getpass.getpass("新密碼（畫面不會顯示）：")
    if password != getpass.getpass("再輸入一次新密碼："):
        print("兩次密碼不一樣，沒有修改", file=sys.stderr)
        return 1

    init_engine(Settings().sqlalchemy_url())
    with SessionLocal() as db:
        user = get_user_by_email(db, email)
        if user is None:
            print(f"找不到 {email}", file=sys.stderr)
            return 1
        try:
            reset_password(db, target=user, new_password=password)
        except UserError as exc:
            print(f"修改失敗：{exc}", file=sys.stderr)
            return 1
        # 指令沒有網頁請求，稽核紀錄的 IP 記成 cli
        db.add(AuditLog(actor_id=None, action=USER_PASSWORD_RESET, target_type="user",
                        target_id=user.id, after={"via": "cli"}, ip="cli"))
        db.commit()
        print(f"已重設 {user.email} 的密碼，他所有已登入的裝置都已登出")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="模具追蹤系統管理指令")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("create-admin", help="建立管理員帳號")
    # email、姓名可以用參數給，也可以不給、執行時再問；密碼一律執行時輸入
    p.add_argument("--email")
    p.add_argument("--name")
    p.set_defaults(func=create_admin)

    p = sub.add_parser("reset-password", help="重設某人的密碼（管理員忘記密碼時用）")
    p.add_argument("--email")
    p.set_defaults(func=reset_password_cmd)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
