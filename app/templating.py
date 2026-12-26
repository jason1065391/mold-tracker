"""網頁模板（Jinja2 ≈ Laravel 的 Blade）。

模板放在 app/templates/，語法對照：
    {{ user.name }}             ≈ Blade 的 {{ $user->name }}（一樣會自動跳脫，防 XSS）
    {% extends "base.html" %}   ≈ @extends('base')
    {% block content %}         ≈ @section('content')
"""

from pathlib import Path

from fastapi.templating import Jinja2Templates

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
