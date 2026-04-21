"""图片处理：缩略图 / 压缩 / EXIF 旋转矫正。

为什么在 upload 路径做：
- 头像 / 封面直接原图存，大图多人访问带宽爆炸；
- iOS 拍照的 JPEG 带 EXIF orientation，直出会横过来；
- 原图 PNG 又大又没必要，统一转 JPEG + quality=85 一刀切。

设计：
- `process_image(bytes, mime)` → 返 (新字节, 新 mime, 新扩展名)
- 支持的输入 MIME：image/{png,jpeg,gif,webp,svg+xml}
- 输出：PNG/JPEG/WebP 统一成 JPEG（quality 85, progressive）；
        GIF（动图）和 SVG（矢量）原样透传，不处理
- `generate_thumbnail(bytes, size)` → 单独给头像生成小方图（裁中心 + 缩放）
"""

from __future__ import annotations

import io
from typing import Literal

from PIL import Image, ImageOps

# 主图最大宽 / 高；超过就等比缩
_MAX_DIM = 1600
# JPEG 质量
_JPEG_QUALITY = 85

# 这些 MIME 不做处理，原样透传（动图 / 矢量）
_PASSTHROUGH_MIMES = frozenset({"image/gif", "image/svg+xml"})


def process_image(
    data: bytes,
    mime: str,
) -> tuple[bytes, str, str]:
    """压缩 + 旋转矫正，返回 (新字节, 新 mime, 新扩展名)。

    非图片 / 不支持的类型返回原样。
    """
    if mime in _PASSTHROUGH_MIMES:
        ext = ".gif" if mime == "image/gif" else ".svg"
        return data, mime, ext

    if not mime.startswith("image/"):
        return data, mime, ""

    try:
        opened = Image.open(io.BytesIO(data))
        # EXIF 旋转矫正 + 去除元数据（小+隐私）
        img: Image.Image | None = ImageOps.exif_transpose(opened)
        if img is None:
            return data, mime, ""

        # RGBA → RGB（存 JPEG 不能带 alpha）。保留 mode=P/1 等要先转 RGB。
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")

        # 超大图等比缩到 _MAX_DIM
        max_side = max(img.size)
        if max_side > _MAX_DIM:
            ratio = _MAX_DIM / max_side
            new_size = (int(img.size[0] * ratio), int(img.size[1] * ratio))
            img = img.resize(new_size, Image.Resampling.LANCZOS)

        out = io.BytesIO()
        img.save(
            out,
            format="JPEG",
            quality=_JPEG_QUALITY,
            progressive=True,
            optimize=True,
        )
        return out.getvalue(), "image/jpeg", ".jpg"
    except Exception:  # 坏文件 / 不可解码：原样返回让上传层决定
        return data, mime, ""


Fit = Literal["cover", "contain"]


def generate_thumbnail(
    data: bytes,
    size: tuple[int, int] = (128, 128),
    *,
    fit: Fit = "cover",
) -> tuple[bytes, str, str]:
    """生成缩略图，返回 (新字节, "image/jpeg", ".jpg")。

    - `cover`：裁中心保满版（头像常用）；
    - `contain`：等比缩至完全可见 + 白底（保留比例）。

    坏文件抛 ValueError —— 上层可决定用默认头像占位。
    """
    try:
        opened = Image.open(io.BytesIO(data))
        img: Image.Image = ImageOps.exif_transpose(opened) or opened
        if img.mode not in ("RGB", "L"):
            img = img.convert("RGB")

        if fit == "cover":
            thumb = ImageOps.fit(img, size, method=Image.Resampling.LANCZOS)
        else:
            thumb = ImageOps.contain(img, size, method=Image.Resampling.LANCZOS)

        out = io.BytesIO()
        thumb.save(
            out,
            format="JPEG",
            quality=_JPEG_QUALITY,
            progressive=True,
            optimize=True,
        )
        return out.getvalue(), "image/jpeg", ".jpg"
    except Exception as exc:
        # Pillow 坏文件在 open / transpose / save 多处都可能抛 OSError
        raise ValueError(f"图片解析失败：{exc}") from exc
