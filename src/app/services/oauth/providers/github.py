"""GitHub OAuth2 provider。

官方文档：https://docs.github.com/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps
流程：authorize → code → exchange token → fetch /user → 可选 fetch /user/emails
"""

from __future__ import annotations

from urllib.parse import urlencode

import httpx

from app.services.oauth.base import ExternalProfile, OAuthProvider

_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
_TOKEN_URL = "https://github.com/login/oauth/access_token"  # noqa: S105 - public URL
_USER_URL = "https://api.github.com/user"
_EMAILS_URL = "https://api.github.com/user/emails"


class GitHubProvider(OAuthProvider):
    name = "github"
    default_scope = "read:user user:email"

    def __init__(self, *, client_id: str, client_secret: str) -> None:
        self._client_id = client_id
        self._client_secret = client_secret

    def authorization_url(self, *, state: str, redirect_uri: str) -> str:
        params = {
            "client_id": self._client_id,
            "redirect_uri": redirect_uri,
            "scope": self.default_scope,
            "state": state,
            "allow_signup": "true",
        }
        return f"{_AUTHORIZE_URL}?{urlencode(params)}"

    async def exchange_profile(self, *, code: str, redirect_uri: str) -> ExternalProfile:
        async with httpx.AsyncClient(timeout=10.0) as c:
            token_resp = await c.post(
                _TOKEN_URL,
                data={
                    "client_id": self._client_id,
                    "client_secret": self._client_secret,
                    "code": code,
                    "redirect_uri": redirect_uri,
                },
                headers={"Accept": "application/json"},
            )
            token_resp.raise_for_status()
            token_data = token_resp.json()
            access_token = token_data.get("access_token")
            if not access_token:
                raise RuntimeError(f"GitHub token exchange 失败：{token_data}")

            auth = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
            user_resp = await c.get(_USER_URL, headers=auth)
            user_resp.raise_for_status()
            user = user_resp.json()

            # /user 可能不含 email（用户设私密）；兜底查 /user/emails 取 primary
            email: str | None = user.get("email")
            if not email:
                try:
                    emails_resp = await c.get(_EMAILS_URL, headers=auth)
                    emails_resp.raise_for_status()
                    for row in emails_resp.json():
                        if row.get("primary") and row.get("verified"):
                            email = row.get("email")
                            break
                except httpx.HTTPError:
                    email = None

        return ExternalProfile(
            external_id=str(user["id"]),
            username=user.get("login"),
            email=email,
            nickname=user.get("name") or user.get("login"),
            avatar_url=user.get("avatar_url"),
        )
