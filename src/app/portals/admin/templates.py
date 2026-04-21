"""Jinja2 模板工厂：供 admin portal 所有 view 共用。

挂 context_processor 把 CSRF token 注入模板上下文，方便表单渲染 hidden 字段。
"""

from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.middleware.csrf import get_csrf_token
from app.portals.flash import read_flash

_PROJECT_ROOT = Path(__file__).resolve().parents[4]
templates = Jinja2Templates(directory=str(_PROJECT_ROOT / "templates"))


def _admin_context(request: Request) -> dict[str, Any]:
    return {
        "csrf_token": get_csrf_token(request),
        "current_flash": read_flash(request),
    }


templates.context_processors.append(_admin_context)
