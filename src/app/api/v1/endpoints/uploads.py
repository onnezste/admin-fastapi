"""文件上传 REST endpoint。"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser
from app.api.rate_limit import rate_limit
from app.services import upload as upload_service
from app.services.upload import (
    FileTooLargeError,
    InvalidCategoryError,
    UnsupportedMimeError,
)

router = APIRouter(prefix="/uploads", tags=["uploads"])


class UploadResponse(BaseModel):
    """上传成功响应。"""

    url: str = Field(description="公开访问 URL（相对路径），拼 Host 即可直连")
    thumb_url: str | None = Field(
        default=None,
        description="缩略图 URL；仅 category=avatar 时有值，128x128 JPEG",
    )
    category: str = Field(description="分类")


@router.post(
    "",
    response_model=UploadResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit("api_upload", limit=20, window_sec=60, by="user"))],
)
async def upload_file(
    _current: CurrentUser,
    file: Annotated[UploadFile, File(description="待上传的文件；图片类 MIME 白名单")],
    category: Annotated[str, Form(description="分类：avatar / notice / generic")] = "generic",
) -> UploadResponse:
    """登录用户上传图片，返回可公开访问的 URL。

    - 需登录（仅此一条门禁，不挂 RBAC；任何合法用户都能传头像）；
    - 大小与 MIME 在 service 层校验；
    - 图片自动 EXIF 矫正 + 压缩；avatar 额外生成 128x128 缩略图；
    - 失败按异常类型映射为 400 / 413 / 415。
    """
    try:
        result = await upload_service.save_upload(file, category=category)
    except UnsupportedMimeError as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, detail=str(exc)) from exc
    except FileTooLargeError as exc:
        raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail=str(exc)) from exc
    except InvalidCategoryError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return UploadResponse(url=result.url, thumb_url=result.thumb_url, category=category)
