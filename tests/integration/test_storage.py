"""对象存储抽象：local 后端读写往返。S3 后端的集成测试需要外部服务，留给 manual。"""

from pathlib import Path

from app.services.storage import LocalStorage


async def test_local_storage_put_creates_file_and_returns_url(tmp_path: Path) -> None:
    storage = LocalStorage(root=tmp_path, url_prefix="/uploads")
    url = await storage.put_object(
        b"hello world",
        key="sub/dir/test.txt",
        content_type="text/plain",
    )
    assert url == "/uploads/sub/dir/test.txt"
    assert (tmp_path / "sub/dir/test.txt").read_bytes() == b"hello world"


async def test_local_storage_delete_removes_file(tmp_path: Path) -> None:
    storage = LocalStorage(root=tmp_path, url_prefix="/uploads")
    await storage.put_object(b"x", key="a.txt", content_type="text/plain")
    assert (tmp_path / "a.txt").exists()
    await storage.delete_object("a.txt")
    assert not (tmp_path / "a.txt").exists()


async def test_local_storage_delete_missing_is_silent(tmp_path: Path) -> None:
    storage = LocalStorage(root=tmp_path, url_prefix="/uploads")
    # 删不存在的 key 不应抛异常
    await storage.delete_object("nope.txt")
