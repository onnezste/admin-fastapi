"""C 端偏好切换：语言 / 主题。

两个偏好都以 Cookie 持久化，URL 形式：
- POST /prefs/language  body: lang=en  → 设 Cookie，重定向 next
- POST /prefs/theme     body: theme=dark

也提供 GET 版本方便"链接切换"（无 JS 场景），避免用户被强制走表单。
"""

from typing import Annotated

from fastapi import APIRouter, Form, Request
from starlette.responses import RedirectResponse, Response

from app.core.i18n import LANG_COOKIE_MAX_AGE, LANG_COOKIE_NAME, SUPPORTED_LANGS
from app.portals.client.templates import (
    SUPPORTED_THEMES,
    THEME_COOKIE_NAME,
)

router = APIRouter(prefix="/prefs", tags=["client-prefs"])


def _safe_next(raw: str | None) -> str:
    if raw and raw.startswith("/") and not raw.startswith("//"):
        return raw
    return "/"


def _build_redirect(next_path: str, key: str, value: str, max_age: int) -> Response:
    """构造一个带 Set-Cookie 的 302 响应。"""
    response = RedirectResponse(_safe_next(next_path), status_code=302)
    response.set_cookie(
        key=key,
        value=value,
        max_age=max_age,
        httponly=False,  # 需要前端 JS 可读，便于无刷新切换时同步状态
        samesite="lax",
        path="/",
    )
    return response


@router.get("/language", name="client.prefs.language")
@router.post("/language", name="client.prefs.language_submit")
async def set_language(
    request: Request,
    lang: Annotated[str, Form()] = "",
) -> Response:
    """语言切换；GET 可以用 ?lang=en 链接，POST 可用表单。"""
    if not lang:
        lang = request.query_params.get("lang", "")
    if lang not in SUPPORTED_LANGS:
        return RedirectResponse("/", status_code=302)
    next_path = request.query_params.get("next") or "/"
    return _build_redirect(next_path, LANG_COOKIE_NAME, lang, LANG_COOKIE_MAX_AGE)


@router.get("/theme", name="client.prefs.theme")
@router.post("/theme", name="client.prefs.theme_submit")
async def set_theme(
    request: Request,
    theme: Annotated[str, Form()] = "",
) -> Response:
    """主题切换：light / dark。"""
    if not theme:
        theme = request.query_params.get("theme", "")
    if theme not in SUPPORTED_THEMES:
        return RedirectResponse("/", status_code=302)
    next_path = request.query_params.get("next") or "/"
    return _build_redirect(next_path, THEME_COOKIE_NAME, theme, LANG_COOKIE_MAX_AGE)
