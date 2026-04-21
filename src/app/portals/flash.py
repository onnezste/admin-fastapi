"""Flash 消息：PRG 模式下跨 302 传一次性 toast。

为什么走 Cookie 而不是 query string：
- URL 里带 `?success=xxx` 会污染书签 / 分享链接；刷新也会重现；
- Cookie 设 30 秒 TTL，模板层渲染完 toast 由前端 Alpine.js 立即清掉，
  刷新后不会重现（即便刷新前 JS 没跑到，30s 自然过期）。

实现：
- server: `flash(response, level, message)` → Set-Cookie `flash`（非 HttpOnly，JS 可读）
- template: `current_flash` context 变量 —— 两个 portal 的 templates.py 里解码
- 前端：`_shared/_toast.html` 渲染 + `document.cookie = 'flash=; Max-Age=0'`
"""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from typing import Literal

from starlette.requests import Request
from starlette.responses import Response

FlashLevel = Literal["success", "info", "warning", "error"]
FLASH_COOKIE = "flash"
_COOKIE_MAX_AGE = 30  # JS 应在渲染时清掉，这只是兜底过期


@dataclass(frozen=True)
class FlashMessage:
    level: FlashLevel
    text: str


def flash(response: Response, level: FlashLevel, text: str) -> None:
    """在下发的响应上附加一次性 toast。

    用法：
        response = RedirectResponse("/admin/users", status_code=302)
        flash(response, "success", "用户已创建")
        return response
    """
    payload = json.dumps({"level": level, "text": text}, ensure_ascii=False)
    encoded = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii")
    response.set_cookie(
        key=FLASH_COOKIE,
        value=encoded,
        max_age=_COOKIE_MAX_AGE,
        # 故意不 HttpOnly —— 前端 Alpine.js 需要读内容 + 删 cookie
        httponly=False,
        samesite="lax",
        path="/",
    )


def read_flash(request: Request) -> FlashMessage | None:
    """从 request.cookies 解出 flash；无效内容返 None。

    不主动清 cookie —— 由前端 JS 渲染完 toast 自己清（避免 template
    context_processor 拿不到 response 的问题）。30s TTL 兜底。
    """
    raw = request.cookies.get(FLASH_COOKIE)
    if not raw:
        return None
    try:
        decoded = base64.urlsafe_b64decode(raw.encode("ascii")).decode("utf-8")
        data = json.loads(decoded)
    except (ValueError, UnicodeDecodeError):
        return None
    level = data.get("level")
    text = data.get("text")
    if level not in ("success", "info", "warning", "error") or not isinstance(text, str):
        return None
    return FlashMessage(level=level, text=text)
