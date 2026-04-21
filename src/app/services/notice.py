"""Notice 业务编排层。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notice import Notice
from app.repositories import notice as notice_repo
from app.schemas.notice import NoticeCreate, NoticeUpdate


class NoticeServiceError(Exception):
    """Notice 服务层异常基类。"""


class NoticeNotFoundError(NoticeServiceError):
    def __init__(self, notice_id: int) -> None:
        super().__init__(f"公告 {notice_id} 不存在")


async def create_notice(
    session: AsyncSession,
    payload: NoticeCreate,
    *,
    operator_id: int | None = None,
) -> Notice:
    notice = Notice(
        title=payload.title,
        summary=payload.summary,
        content=payload.content,
        cover_url=payload.cover_url,
        publish_at=payload.publish_at,
        status=payload.status,
        author_user_id=operator_id,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(notice)
    await session.flush()
    return notice


async def update_notice(
    session: AsyncSession,
    notice_id: int,
    payload: NoticeUpdate,
    *,
    operator_id: int | None = None,
) -> Notice:
    notice = await notice_repo.get_by_id(session, notice_id)
    if notice is None:
        raise NoticeNotFoundError(notice_id)
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(notice, field, value)
    notice.updated_by_id = operator_id
    session.add(notice)
    await session.flush()
    return notice


async def delete_notice(
    session: AsyncSession,
    notice_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    notice = await notice_repo.get_by_id(session, notice_id)
    if notice is None:
        raise NoticeNotFoundError(notice_id)
    await notice_repo.soft_delete(session, notice)
    notice.updated_by_id = operator_id
