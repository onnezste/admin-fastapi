"""Jinja2 模板工厂：client portal 共用。

附带注入 i18n 与主题上下文处理器：
- `t(key)` 全局函数：视图层无需显式传；
- `current_lang` / `current_theme` 变量：模板可直接读；
- 自动按 request 解析语言 + 主题 Cookie。
"""

from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates

from app.core import i18n
from app.middleware.csrf import get_csrf_token
from app.portals.flash import read_flash

_PROJECT_ROOT = Path(__file__).resolve().parents[4]
templates = Jinja2Templates(directory=str(_PROJECT_ROOT / "templates"))

THEME_COOKIE_NAME = "theme"
SUPPORTED_THEMES: tuple[str, ...] = ("light", "dark")
DEFAULT_THEME = "light"


def _detect_theme(request: Request) -> str:
    """Cookie 里取主题偏好；不合法或缺失则默认 light。"""
    raw = request.cookies.get(THEME_COOKIE_NAME)
    return raw if raw in SUPPORTED_THEMES else DEFAULT_THEME


def client_context(request: Request) -> dict[str, Any]:
    """Starlette 的 context_processor 接口：每次渲染时合并进上下文。"""
    lang = i18n.detect_lang(request)
    theme = _detect_theme(request)
    return {
        "t": lambda key: i18n.translate(lang, key),
        "current_lang": lang,
        "current_theme": theme,
        "supported_langs": i18n.SUPPORTED_LANGS,
        "csrf_token": get_csrf_token(request),
        "current_flash": read_flash(request),
    }


# 把 context_processor 注入到 client 的 Jinja2Templates 实例；每次渲染时自动合并
templates.context_processors.append(client_context)
