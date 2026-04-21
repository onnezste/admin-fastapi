"""admin SSR 重定向工具：防开放重定向 / header 注入。

直接 `RedirectResponse(f"/admin/users?error={msg}")` 把动态字符串拼进
URL 有两个隐患：
1. header 注入：msg 含 `\r\n` 时构造 set-cookie / 跳去外站；
2. 开放重定向：msg 含 `//evil.com` 引诱浏览器跨站跳转。

本模块统一用 urllib 转义 query 参数 + 强制本地路径校验。
"""

from urllib.parse import quote

from starlette.responses import RedirectResponse

# 允许重定向的路径前缀：所有 admin 视图只在本 portal 内跳转
_ALLOWED_PREFIX = "/admin"


def admin_redirect(
    path: str,
    *,
    error: str | None = None,
    status_code: int = 302,
) -> RedirectResponse:
    """构造 302 到 admin 内路径；外链 / 非法字符直接 fallback 到 /admin。

    - path 必须以 /admin 开头且不含回车换行（防 header 注入）；
    - error 消息经 urllib.quote 转义，绝不拼进路径本身。
    """
    if "\r" in path or "\n" in path or not path.startswith(_ALLOWED_PREFIX):
        path = _ALLOWED_PREFIX
    url = path
    if error:
        # 清理控制字符后再 quote；双保险
        cleaned = error.replace("\r", " ").replace("\n", " ")
        url = f"{path}?error={quote(cleaned, safe='')}"
    return RedirectResponse(url, status_code=status_code)
