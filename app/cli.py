"""管理指令（≈ Laravel 的 artisan 自訂指令）。

用法：
    uv run python -m app.cli create-admin

系統剛建好時沒有任何帳號、沒人能登入，所以第一個管理員要用指令建立。
密碼用 getpass 輸入：畫面上不顯示、也不會留在 shell 的歷史紀錄裡。
"""

import argparse
import getpass
import sys

from app.config import Settings
from app.db import SessionLocal, init_engine
from app.models import Role
from app.users import UserError, create_user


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
        db.commit()
        print(f"已建立管理員：{user.email}（id={user.id}）")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="模具追蹤系統管理指令")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("create-admin", help="建立管理員帳號")
    # email、姓名可以用參數給，也可以不給、執行時再問；密碼一律執行時輸入
    p.add_argument("--email")
    p.add_argument("--name")
    p.set_defaults(func=create_admin)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
