"""C 端 OAuth 登录路由：/oauth/{provider}/{login,callback}。

防 CSRF：生成 32 字节 random state，同时写入 Cookie 和授权 URL；
callback 时比对 Cookie vs query，不一致直接拒。

成功后等同于普通登录：下发 member_access / refresh cookies + 跳 next。
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.core.config import get_settings
from app.core.db import get_session
from app.core.security import create_access_token, create_refresh_token
from app.models.member_oauth_identity import OAuthProvider as OAuthProviderEnum
from app.portals.client.deps import (
    MEMBER_ACCESS_COOKIE_NAME,
    MEMBER_REFRESH_COOKIE_NAME,
    MEMBER_TOKEN_SCOPE,
)
from app.services.feature_flag import is_enabled as feature_enabled
from app.services.oauth import get_provider, login_or_link
from app.services.oauth.providers import OAuthNotConfiguredError

router = APIRouter(prefix="/oauth", tags=["client-oauth"])

_STATE_COOKIE_PREFIX = "oauth_state_"  # + provider
_FEATURE_FLAG = {
    "github": "auth.oauth_github",
    "wechat": "auth.oauth_wechat",
    "google": "auth.oauth_google",
}


def _state_cookie_name(provider: str) -> str:
    return f"{_STATE_COOKIE_PREFIX}{provider}"


def _safe_next(raw: str | None) -> str:
    if raw and raw.startswith("/") and not raw.startswith("//"):
        return raw
    return "/"


def _callback_url(provider: str) -> str:
    settings = get_settings()
    return f"{settings.site_url.rstrip('/')}/oauth/{provider}/callback"


def _set_member_cookies(response: Response, member_id: int) -> None:
    settings = get_settings()
    extra = {"scope": MEMBER_TOKEN_SCOPE}
    response.set_cookie(
        key=MEMBER_ACCESS_COOKIE_NAME,
        value=create_access_token(member_id, extra_claims=extra),
        max_age=settings.access_token_expire_minutes * 60,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )
    response.set_cookie(
        key=MEMBER_REFRESH_COOKIE_NAME,
        value=create_refresh_token(member_id),
        max_age=settings.refresh_token_expire_days * 24 * 3600,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/api/v1/member-auth",
    )


@router.get("/{provider}/login", name="client.oauth_login")
async def oauth_login(
    provider: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    next: str = "/",
) -> Response:
    """跳到第三方授权页。Feature flag 关着 / 没配置 → 404 风味的错误。"""
    flag_code = _FEATURE_FLAG.get(provider)
    if not flag_code or not await feature_enabled(session, flag_code):
        return RedirectResponse("/login?oauth=disabled", status_code=302)

    try:
        prov = get_provider(provider)
    except OAuthNotConfiguredError:
        return RedirectResponse("/login?oauth=not_configured", status_code=302)

    state = secrets.token_urlsafe(32)
    settings = get_settings()
    url = prov.authorization_url(state=state, redirect_uri=_callback_url(provider))

    response = RedirectResponse(url, status_code=302)
    # state 与 next 一起塞 cookie；callback 时取出比对
    response.set_cookie(
        key=_state_cookie_name(provider),
        value=f"{state}|{_safe_next(next)}",
        max_age=600,  # 10 分钟应该够走完第三方流程
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path="/",
    )
    return response


def _err_redirect(reason: str) -> Response:
    return RedirectResponse(f"/login?oauth={reason}", status_code=302)


@router.get("/{provider}/callback", name="client.oauth_callback")
async def oauth_callback(  # noqa: PLR0911 - 多个防御分支各自转不同错码，故意如此
    provider: str,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_session)],
    code: str = "",
    state: str = "",
) -> Response:
    """第三方回跳：比对 state → 换 profile → 登录/绑定/新建会员 → 下发 cookies。"""
    if not code or not state:
        return _err_redirect("bad_request")

    cookie_raw = request.cookies.get(_state_cookie_name(provider), "")
    if "|" not in cookie_raw:
        return _err_redirect("state_mismatch")
    saved_state, next_path = cookie_raw.split("|", 1)
    if not secrets.compare_digest(saved_state, state):
        return _err_redirect("state_mismatch")

    try:
        provider_enum = OAuthProviderEnum(provider)
        prov = get_provider(provider)
        profile = await prov.exchange_profile(
            code=code,
            redirect_uri=_callback_url(provider),
        )
    except OAuthNotConfiguredError:
        return _err_redirect("not_configured")
    except ValueError:
        return _err_redirect("unknown_provider")
    except Exception:  # 第三方错误统一返登录页错码
        return _err_redirect("exchange_failed")

    member = await login_or_link(
        session,
        provider=provider_enum,
        profile=profile,
        client_ip=request.client.host if request.client else None,
    )
    await session.commit()
    assert member.id is not None

    redirect = RedirectResponse(_safe_next(next_path), status_code=302)
    redirect.delete_cookie(_state_cookie_name(provider), path="/")
    _set_member_cookies(redirect, member.id)
    return redirect
