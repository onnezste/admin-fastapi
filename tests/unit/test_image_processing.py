"""Pillow 图片处理：压缩 / 缩略图 / EXIF 矫正 / passthrough。"""

import io

from PIL import Image

from app.services.image_processing import generate_thumbnail, process_image


def _make_png(width: int, height: int, mode: str = "RGBA") -> bytes:
    img = Image.new(mode, (width, height), (255, 0, 0, 255) if mode == "RGBA" else (255, 0, 0))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_process_image_converts_png_to_jpeg() -> None:
    original = _make_png(100, 100)
    data, mime, ext = process_image(original, "image/png")
    assert mime == "image/jpeg"
    assert ext == ".jpg"
    # 解析应成功
    Image.open(io.BytesIO(data)).verify()


def test_process_image_downsizes_large_image() -> None:
    original = _make_png(3000, 2000)
    data, _, _ = process_image(original, "image/png")
    new_img = Image.open(io.BytesIO(data))
    assert max(new_img.size) <= 1600


def test_process_image_gif_passthrough() -> None:
    # 简单单帧 GIF
    img = Image.new("P", (10, 10))
    buf = io.BytesIO()
    img.save(buf, format="GIF")
    original = buf.getvalue()
    data, mime, ext = process_image(original, "image/gif")
    assert data == original
    assert mime == "image/gif"
    assert ext == ".gif"


def test_process_image_bad_bytes_returns_as_is() -> None:
    """损坏的图片字节原样返回，由上层决定拒绝或占位。"""
    data, _mime, _ext = process_image(b"not an image", "image/png")
    assert data == b"not an image"


def test_generate_thumbnail_cover_size() -> None:
    original = _make_png(200, 400)
    data, mime, ext = generate_thumbnail(original, (128, 128), fit="cover")
    assert mime == "image/jpeg"
    assert ext == ".jpg"
    thumb = Image.open(io.BytesIO(data))
    assert thumb.size == (128, 128)


def test_generate_thumbnail_contain_preserves_aspect() -> None:
    original = _make_png(400, 100)  # 4:1
    data, _, _ = generate_thumbnail(original, (128, 128), fit="contain")
    thumb = Image.open(io.BytesIO(data))
    assert max(thumb.size) <= 128
    # contain 保留比例：不会撑满到 128x128
    assert thumb.size != (128, 128)


def test_generate_thumbnail_raises_on_invalid() -> None:
    import pytest  # noqa: PLC0415

    with pytest.raises(ValueError):
        generate_thumbnail(b"garbage", (64, 64))
