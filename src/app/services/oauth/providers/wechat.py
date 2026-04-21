"""微信开放平台网页扫码登录 provider（OAuth2 变体）。

官方文档：https://developers.weixin.qq.com/doc/oplatform/Website_App/WeChat_Login/Wechat_Login.html
注意：微信的 profile 字段 (nickname / headimgurl) 从 2022 起要求额外配置；
基础 openid / unionid 始终可取，这里优先用 unionid 做 external_id。
"""

from __future__ import annotations

from urllib.parse import urlencode

import httpx

from app.services.oauth.base import ExternalProfile, OAuthProvider

_AUTHORIZE_URL = "https://open.weixin.qq.com/connect/qrconnect"
_TOKEN_URL = "https://api.weixin.qq.com/sns/oauth2/access_token"  # noqa: S105
_USERINFO_URL = "https://api.weixin.qq.com/sns/userinfo"


class WeChatProvider(OAuthProvider):
    name = "wechat"
    default_scope = "snsapi_login"

    def __init__(self, *, app_id: str, app_secret: str) -> None:
        self._app_id = app_id
        self._app_secret = app_secret

    def authorization_url(self, *, state: str, redirect_uri: str) -> str:
        params = {
            "appid": self._app_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": self.default_scope,
            "state": state,
        }
        return f"{_AUTHORIZE_URL}?{urlencode(params)}#wechat_redirect"

    async def exchange_profile(
        self,
        *,
        code: str,
        redirect_uri: str,
    ) -> ExternalProfile:
        async with httpx.AsyncClient(timeout=10.0) as c:
            token_resp = await c.get(
                _TOKEN_URL,
                params={
                    "appid": self._app_id,
                    "secret": self._app_secret,
                    "code": code,
                    "grant_type": "authorization_code",
                },
            )
            token_resp.raise_for_status()
            td = token_resp.json()
            access_token = td.get("access_token")
            openid = td.get("openid")
            unionid = td.get("unionid") or openid  # 有 unionid 用 unionid 否则退化
            if not access_token or not openid:
                raise RuntimeError(f"WeChat token 交换失败：{td}")

            user_resp = await c.get(
                _USERINFO_URL,
                params={"access_token": access_token, "openid": openid, "lang": "zh_CN"},
            )
            user_resp.raise_for_status()
            u = user_resp.json()

        return ExternalProfile(
            external_id=str(unionid),
            username=None,  # 微信不返稳定 username
            email=None,  # 微信不返邮箱
            nickname=u.get("nickname"),
            avatar_url=u.get("headimgurl"),
        )
