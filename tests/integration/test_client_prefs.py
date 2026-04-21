"""C 端偏好：语言切换 (zh/en) + 主题切换 (light/dark) 冒烟测试。"""

from httpx import AsyncClient


async def test_default_language_is_chinese(client: AsyncClient) -> None:
    """未设 Cookie 时首页使用中文（默认）。"""
    resp = await client.get("/")
    assert resp.status_code == 200
    assert "欢迎访问" in resp.text
    assert 'lang="zh"' in resp.text


async def test_language_switch_to_english(client: AsyncClient) -> None:
    """GET /prefs/language?lang=en 后，首页英文渲染 + Cookie 存储偏好。"""
    resp = await client.get("/prefs/language?lang=en&next=/", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.cookies.get("lang") == "en"

    home = await client.get("/")
    assert "Welcome" in home.text
    assert 'lang="en"' in home.text


async def test_unknown_language_ignored(client: AsyncClient) -> None:
    """非法 lang 值应被忽略，不写 Cookie。"""
    client.cookies.clear()
    resp = await client.get("/prefs/language?lang=fr&next=/", follow_redirects=False)
    assert resp.status_code == 302
    assert "lang" not in resp.cookies


async def test_default_theme_is_light(client: AsyncClient) -> None:
    """默认主题 light，<html> 没有 dark class。"""
    client.cookies.clear()
    resp = await client.get("/")
    assert resp.status_code == 200
    assert 'class=""' in resp.text or 'class="dark"' not in resp.text


async def test_theme_switch_to_dark(client: AsyncClient) -> None:
    """GET /prefs/theme?theme=dark 后，<html> 带 dark class。"""
    resp = await client.get("/prefs/theme?theme=dark&next=/", follow_redirects=False)
    assert resp.status_code == 302
    assert resp.cookies.get("theme") == "dark"

    home = await client.get("/")
    assert 'class="dark"' in home.text


async def test_unknown_theme_ignored(client: AsyncClient) -> None:
    """非法 theme 值应被忽略。"""
    client.cookies.clear()
    resp = await client.get("/prefs/theme?theme=solarized&next=/", follow_redirects=False)
    assert resp.status_code == 302
    assert "theme" not in resp.cookies
