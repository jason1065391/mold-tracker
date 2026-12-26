"""網頁模板（Jinja2 ≈ Laravel 的 Blade）。

模板放在 app/templates/，語法對照：
    {{ user.name }}             ≈ Blade 的 {{ $user->name }}（一樣會自動跳脫，防 XSS）
    {% extends "base.html" %}   ≈ @extends('base')
    {% block content %}         ≈ @section('content')
"""

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates
from markupsafe import Markup

from app.csrf import FORM_FIELD, get_token
from app.models import JobTitle, Molding, ProjectStatus, Role, Stage
from app.permissions import Permission, has_permission

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")

# 模板裡可以直接用（≈ Blade 的 @can）：
#   {% if can(current_user.role, Permission.MANAGE_USERS) %} … {% endif %}
templates.env.globals.update(can=has_permission, Permission=Permission, Role=Role, JobTitle=JobTitle,
                             Stage=Stage, Molding=Molding, ProjectStatus=ProjectStatus)


def csrf_input(request: Request) -> Markup:
    """每個 POST 表單裡放 {{ csrf_input(request) }}（≈ Blade 的 @csrf）。"""
    return Markup('<input type="hidden" name="{}" value="{}">').format(FORM_FIELD, get_token(request))


templates.env.globals["csrf_input"] = csrf_input
