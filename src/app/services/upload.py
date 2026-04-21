"""文件上传服务：通过 storage 抽象层支持 local / S3 双后端。

设计：
- 分类子目录（avatar / notice / generic），方便对象存储按前缀拆访问策略；
- 文件名用 uuid4 + 原扩展名，防止路径穿越与重名覆盖；
- 压缩 + EXIF 矫正：所有图片上传都走 `process_image`，iOS 拍照横屏问题自动修；
- avatar 分类额外生成 128x128 缩略图，URL 放 `thumb_url` 返回；
- 返回公开可访问的 URL（StaticFiles / 公开桶 / presigned 视后端而定）；
- 切后端只改 .env 的 UPLOAD_BACKEND；业务代码零感知。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from fastapi import UploadFile

from app.core.config import get_settings
from app.services.image_processing import generate_thumbnail, process_image
from app.services.storage import get_storage

# 允许的 MIME 与对应扩展名白名单；拒绝其他以防上传恶意脚本
_ALLOWED_MIME: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/svg+xml": ".svg",
}

_ALLOWED_CATEGORIES: frozenset[str] = frozenset({"avatar", "notice", "generic"})

# 会走 process_image 压缩的 MIME（GIF / SVG 不动，见 image_processing）
_PROCESS_MIMES = frozenset({"image/png", "image/jpeg", "image/webp"})


class UploadError(Exception):
    """上传失败基类。"""


class UnsupportedMimeError(UploadError):
    def __init__(self, mime: str) -> None:
        super().__init__(f"不支持的文件类型：{mime}")


class FileTooLargeError(UploadError):
    def __init__(self, size_mb: float, limit_mb: int) -> None:
        super().__init__(f"文件过大：{size_mb:.2f}MB，上限 {limit_mb}MB")


class InvalidCategoryError(UploadError):
    def __init__(self, category: str) -> None:
        super().__init__(f"非法的上传分类：{category}")


@dataclass(frozen=True)
class UploadResult:
    """上传产物；多数调用方只关心 `url`（主图），头像上传会拿到 `thumb_url`。"""

    url: str
    thumb_url: str | None = None


async def save_upload(file: UploadFile, *, category: str = "generic") -> UploadResult:
    """保存上传文件，返回 `UploadResult(url, thumb_url?)`。

    - 先校验分类 / MIME / 大小；
    - 图片（PNG/JPEG/WebP）走 `process_image` 压缩 + EXIF 矫正；
    - category=avatar 时额外生成 128x128 缩略图并返回 thumb_url；
    - key=`<category>/<year>/<month>/<uuid>.<ext>`（缩略图尾缀 `_thumb`）。
    """
    if category not in _ALLOWED_CATEGORIES:
        raise InvalidCategoryError(category)

    mime = (file.content_type or "").lower()
    if mime not in _ALLOWED_MIME:
        raise UnsupportedMimeError(mime or "<unknown>")

    settings = get_settings()
    content = await file.read()
    size_mb = len(content) / (1024 * 1024)
    if size_mb > settings.upload_max_mb:
        raise FileTooLargeError(size_mb, settings.upload_max_mb)

    # 图片压缩 + EXIF 矫正（GIF / SVG 会原样返回）
    if mime in _PROCESS_MIMES:
        content, mime, ext = process_image(content, mime)
    else:
        ext = _ALLOWED_MIME[mime]

    now = datetime.now(UTC)
    uid = uuid.uuid4().hex
    # 用 POSIX 斜杠作为 key 分隔符，兼容 S3 / MinIO 的对象键语义
    base_key = Path(category) / f"{now:%Y}" / f"{now:%m}" / f"{uid}{ext}"

    storage = get_storage()
    main_url = await storage.put_object(content, key=base_key.as_posix(), content_type=mime)

    # 头像额外生成缩略图（128x128 cover）
    thumb_url: str | None = None
    if category == "avatar":
        try:
            thumb_bytes, thumb_mime, thumb_ext = generate_thumbnail(content, (128, 128))
        except ValueError:
            thumb_bytes = b""
        if thumb_bytes:
            thumb_key = Path(category) / f"{now:%Y}" / f"{now:%m}" / f"{uid}_thumb{thumb_ext}"
            thumb_url = await storage.put_object(
                thumb_bytes, key=thumb_key.as_posix(), content_type=thumb_mime
            )

    return UploadResult(url=main_url, thumb_url=thumb_url)
