"""/api/v1/uploads 文件上传集成测试。"""

from pathlib import Path

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ACCESS_COOKIE_NAME
from app.core.config import get_settings
from app.core.security import create_access_token, hash_password
from app.models.user import User

# 10x10 红色 PNG；真实可解码（用于 Pillow 走 process_image 流程）
_TINY_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d494844520000000a0000000a0802000000025058"
    "ea0000001349444154789c63fccf800f30e1956518a9d200412c011379edba26"
    "0000000049454e44ae426082"
)


async def _login(db_session: AsyncSession, client: AsyncClient, username: str) -> User:
    user = User(username=username, password_hash=hash_password("x"))
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    client.cookies[ACCESS_COOKIE_NAME] = create_access_token(user.id or 0)
    return user


async def test_upload_requires_login(client: AsyncClient) -> None:
    """未登录上传 → 401。"""
    resp = await client.post(
        "/api/v1/uploads",
        files={"file": ("t.png", _TINY_PNG, "image/png")},
    )
    assert resp.status_code == 401


async def test_upload_png_success_returns_url(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """合法 PNG 上传 → 201 + URL 以 /uploads/avatar 开头。"""
    await _login(db_session, client, "uploader_ok")

    resp = await client.post(
        "/api/v1/uploads",
        files={"file": ("avatar.png", _TINY_PNG, "image/png")},
        data={"category": "avatar"},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["category"] == "avatar"
    assert body["url"].startswith("/uploads/avatar/")
    # 图片会被 process_image 自动压成 JPEG
    assert body["url"].endswith(".jpg")
    # avatar 额外生成 128x128 缩略图
    assert body["thumb_url"] and body["thumb_url"].endswith("_thumb.jpg")

    # 验证主图落盘
    settings = get_settings()
    project_root = Path(__file__).resolve().parents[2]  # noqa: ASYNC240
    relative = body["url"].replace(settings.upload_url_prefix + "/", "", 1)
    full = project_root / settings.upload_dir / relative
    assert full.exists()
    # 压缩后应是合法 JPEG，不是原 PNG 字节
    assert full.read_bytes().startswith(b"\xff\xd8\xff")  # JPEG magic


async def test_upload_rejects_unsupported_mime(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """非白名单 MIME → 415。"""
    await _login(db_session, client, "uploader_bad_mime")

    resp = await client.post(
        "/api/v1/uploads",
        files={"file": ("evil.exe", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert resp.status_code == 415


async def test_upload_rejects_invalid_category(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """category 不在白名单 → 400。"""
    await _login(db_session, client, "uploader_bad_cat")

    resp = await client.post(
        "/api/v1/uploads",
        files={"file": ("x.png", _TINY_PNG, "image/png")},
        data={"category": "../hack"},
    )
    assert resp.status_code == 400
