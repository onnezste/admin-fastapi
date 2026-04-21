"""轻量 i18n：基于 `locales/{lang}.json` 的键值字典 + 点号路径查找。

设计原则（v1，够用即可；以后要做复数形式 / 占位符 / ICU 再换 Babel）：
- 启动时一次性加载所有语言包到内存；支持的语言列在 `SUPPORTED_LANGS`；
- 查找键用点号分层：`t("login.title")`；找不到时返回键本身（而不是抛错），
  避免一条翻译漏了导致整页 500；
- 语言偏好按优先级取：`?lang=` 查询参数 > `lang` Cookie > 浏览器 Accept-Language
  > 默认 `zh`；
- 仅服务 C 端 portal；admin 继续 zh 单语不接入。
"""

import json
from functools import cache
from pathlib import Path

from fastapi import Request

SUPPORTED_LANGS: tuple[str, ...] = ("zh", "en")
DEFAULT_LANG = "zh"
LANG_COOKIE_NAME = "lang"
LANG_COOKIE_MAX_AGE = 60 * 60 * 24 * 365  # 1 年

_LOCALES_DIR = Path(__file__).resolve().parents[3] / "locales"


@cache
def _load(lang: str) -> dict[str, object]:
    """加载并缓存语言包；未知语言返回空字典（将统一走键回退）。"""
    path = _LOCALES_DIR / f"{lang}.json"
    if not path.is_file():
        return {}
    with path.open("r", encoding="utf-8") as fp:
        data: dict[str, object] = json.load(fp)
    return data


def _lookup(data: dict[str, object], key: str) -> str | None:
    """在嵌套字典里按点号路径查找；找不到返回 None。"""
    node: object = data
    for part in key.split("."):
        if not isinstance(node, dict):
            return None
        node = node.get(part)
        if node is None:
            return None
    return node if isinstance(node, str) else None


def translate(lang: str, key: str) -> str:
    """翻译；未命中时回退到默认语言，再不命中返回键本身。"""
    if lang in SUPPORTED_LANGS:
        value = _lookup(_load(lang), key)
        if value is not None:
            return value
    if lang != DEFAULT_LANG:
        fallback = _lookup(_load(DEFAULT_LANG), key)
        if fallback is not None:
            return fallback
    return key


def detect_lang(request: Request) -> str:
    """按优先级解析当前语言：?lang= > Cookie > Accept-Language > 默认。

    `?lang=` 会被视图层捕获并写入 Cookie 做持久化，这里不改状态。
    """
    q = request.query_params.get("lang")
    if q in SUPPORTED_LANGS:
        return q
    cookie_lang = request.cookies.get(LANG_COOKIE_NAME)
    if cookie_lang in SUPPORTED_LANGS:
        return cookie_lang
    accept = request.headers.get("accept-language", "")
    # 极简解析：取第一段主语言；en-US → en
    primary = accept.split(",", 1)[0].split("-", 1)[0].lower().strip()
    if primary in SUPPORTED_LANGS:
        return primary
    return DEFAULT_LANG
