"""对象存储抽象：local 文件系统 / S3（MinIO / Cloudflare R2 / AWS S3 / 阿里云 OSS）。

提供统一接口 `put_object` / `delete_object`；返回公开可访问 URL。

- `upload_backend=local`：沿用 StaticFiles 挂载的 uploads/ 目录，URL 相对本站
- `upload_backend=s3`：走 aioboto3，URL 是对象存储的公开地址（或预签名 URL，见下方）

切换方式：改 `.env` 的 `UPLOAD_BACKEND=s3` + 配 S3_* 字段，无需改业务代码。
"""

from __future__ import annotations

import contextlib
from pathlib import Path
from typing import Protocol

from app.core.config import get_settings


class ObjectStorage(Protocol):
    """所有存储后端的共同契约。"""

    async def put_object(
        self,
        data: bytes,
        *,
        key: str,
        content_type: str,
    ) -> str:
        """上传字节流到指定 key，返回公开访问 URL。"""
        ...

    async def delete_object(self, key: str) -> None:
        """按 key 删除对象；不存在时不抛错。"""
        ...


# ---------- Local 文件系统 ----------


class LocalStorage:
    """把文件写到本地目录 + StaticFiles 挂载成 URL。"""

    def __init__(self, root: Path, url_prefix: str) -> None:
        self.root = root
        self.url_prefix = url_prefix.rstrip("/")

    async def put_object(self, data: bytes, *, key: str, content_type: str) -> str:
        path = self.root / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return f"{self.url_prefix}/{key}"

    async def delete_object(self, key: str) -> None:
        path = self.root / key
        with contextlib.suppress(FileNotFoundError):
            path.unlink()


# ---------- S3 兼容 ----------


class S3Storage:
    """aioboto3 封装；兼容 AWS S3 / MinIO / Cloudflare R2 / 阿里云 OSS。

    URL 策略：
    - 配了 `S3_PUBLIC_URL_BASE` → 直接拼（CDN / 公开桶 → 快）
    - 否则返回 presigned GET URL（私有桶 → 读需短期 URL）
    """

    def __init__(
        self,
        *,
        endpoint_url: str,
        access_key: str,
        secret_key: str,
        region: str,
        bucket: str,
        public_url_base: str = "",
        presign_ttl_sec: int = 3600,
    ) -> None:
        # aioboto3 session 按需 lazy 建，避免模块加载期就连 S3
        self._endpoint_url = endpoint_url or None
        self._access_key = access_key
        self._secret_key = secret_key
        self._region = region
        self._bucket = bucket
        self._public_url_base = public_url_base.rstrip("/")
        self._presign_ttl_sec = presign_ttl_sec

    def _session(self) -> object:
        """aioboto3 的 Session；每次调用都新建，cheap（底层 boto3 session 有缓存）。"""
        import aioboto3  # noqa: PLC0415 - 懒加载，未启用 S3 时连 import 都不触发

        return aioboto3.Session(
            aws_access_key_id=self._access_key,
            aws_secret_access_key=self._secret_key,
            region_name=self._region,
        )

    async def put_object(self, data: bytes, *, key: str, content_type: str) -> str:
        session = self._session()
        async with session.client("s3", endpoint_url=self._endpoint_url) as s3:  # type: ignore[attr-defined]
            await s3.put_object(
                Bucket=self._bucket,
                Key=key,
                Body=data,
                ContentType=content_type,
            )
            if self._public_url_base:
                return f"{self._public_url_base}/{key}"
            url = await s3.generate_presigned_url(
                "get_object",
                Params={"Bucket": self._bucket, "Key": key},
                ExpiresIn=self._presign_ttl_sec,
            )
            return str(url)

    async def delete_object(self, key: str) -> None:
        session = self._session()
        async with session.client("s3", endpoint_url=self._endpoint_url) as s3:  # type: ignore[attr-defined]
            with contextlib.suppress(Exception):
                await s3.delete_object(Bucket=self._bucket, Key=key)


# ---------- 工厂 ----------


def get_storage() -> ObjectStorage:
    """按 settings.upload_backend 返回单例后端。"""
    settings = get_settings()
    if settings.upload_backend == "s3":
        return S3Storage(
            endpoint_url=settings.s3_endpoint_url,
            access_key=settings.s3_access_key,
            secret_key=settings.s3_secret_key.get_secret_value(),
            region=settings.s3_region,
            bucket=settings.s3_bucket,
            public_url_base=settings.s3_public_url_base,
        )
    # 默认 local
    raw = Path(settings.upload_dir)
    root = raw if raw.is_absolute() else Path(__file__).resolve().parents[3] / raw
    root.mkdir(parents=True, exist_ok=True)
    return LocalStorage(root=root, url_prefix=settings.upload_url_prefix)
