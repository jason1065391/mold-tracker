"""使用者的測試：密碼雜湊、建立使用者的檢查、資料庫限制、建立管理員指令。"""

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app import cli
from app.models import Role, User
from app.security import hash_password, verify_password
from app.users import UserError, create_user, get_user_by_email


# ---- 密碼雜湊 ----

def test_password_hash_and_verify():
    h = hash_password("correct-horse")
    assert h != "correct-horse"  # 不是存明碼
    assert h.startswith("$argon2")  # 用的是 Argon2
    assert verify_password("correct-horse", h)
    assert not verify_password("wrong-password", h)


def test_same_password_gives_different_hash():
    # 有加鹽：兩個人用同一個密碼，資料庫裡也看不出來
    assert hash_password("same-password") != hash_password("same-password")


# ---- 建立使用者 ----

def test_create_user(db):
    user = create_user(db, email="  PM@Example.com ", name="王小明", password="pass1234", role=Role.PM)
    db.commit()
    assert user.id is not None
    assert user.email == "pm@example.com"  # 去空白、轉小寫
    assert user.role == "pm"
    assert user.is_active is True
    assert verify_password("pass1234", user.password_hash)
    assert user.created_at is not None


def test_email_is_case_insensitive(db):
    create_user(db, email="a@example.com", name="A", password="pass1234", role=Role.PM)
    with pytest.raises(UserError, match="已經有帳號"):
        create_user(db, email="A@EXAMPLE.COM", name="B", password="pass1234", role=Role.PM)
    assert get_user_by_email(db, "A@Example.com") is not None


@pytest.mark.parametrize(
    ("email", "name", "password", "message"),
    [
        ("no-at-sign", "A", "pass1234", "email 格式"),
        ("a@example.com", "   ", "pass1234", "姓名不能空白"),
        ("a@example.com", "A", "short", "至少要 8"),
    ],
)
def test_create_user_validation(db, email, name, password, message):
    with pytest.raises(UserError, match=message):
        create_user(db, email=email, name=name, password=password, role=Role.ENGINEER)


def test_unknown_role_rejected_by_code(db):
    with pytest.raises(ValueError):
        create_user(db, email="a@example.com", name="A", password="pass1234", role="hacker")


def test_unknown_role_rejected_by_database(db):
    # 就算繞過程式直接寫資料庫，檢查限制也會擋下來
    with pytest.raises(IntegrityError):
        db.execute(text(
            "INSERT INTO users (email, name, password_hash, role) "
            "VALUES ('x@example.com', 'X', 'h', 'hacker')"
        ))
        db.flush()


def test_repr_hides_password_hash(db):
    user = create_user(db, email="a@example.com", name="A", password="pass1234", role=Role.PM)
    assert "argon2" not in repr(user)


def test_role_labels():
    assert Role.MANAGER.label == "主管"
    assert Role.BOSS.label == "老闆"


# ---- 建立管理員指令 ----

def _fake_getpass(answers):
    it = iter(answers)
    return lambda prompt="": next(it)


def test_cli_create_admin(db, monkeypatch, capsys):
    monkeypatch.setattr(cli.getpass, "getpass", _fake_getpass(["admin-pass", "admin-pass"]))
    code = cli.main(["create-admin", "--email", "Admin@Example.com", "--name", "系統管理員"])
    assert code == 0
    assert "已建立管理員：admin@example.com" in capsys.readouterr().out

    admin = db.scalar(select(User).where(User.email == "admin@example.com"))
    assert admin.role == "admin"
    assert verify_password("admin-pass", admin.password_hash)


def test_cli_password_mismatch(db, monkeypatch, capsys):
    monkeypatch.setattr(cli.getpass, "getpass", _fake_getpass(["admin-pass", "different"]))
    code = cli.main(["create-admin", "--email", "a@example.com", "--name", "A"])
    assert code == 1
    assert "兩次密碼不一樣" in capsys.readouterr().err
    assert db.scalar(select(User)) is None


def test_cli_duplicate_email(db, monkeypatch, capsys):
    create_user(db, email="a@example.com", name="A", password="pass1234", role=Role.PM)
    db.commit()
    monkeypatch.setattr(cli.getpass, "getpass", _fake_getpass(["admin-pass", "admin-pass"]))
    code = cli.main(["create-admin", "--email", "a@example.com", "--name", "A"])
    assert code == 1
    assert "已經有帳號" in capsys.readouterr().err
