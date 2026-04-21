"""C 端站内信视图：列表 / 已读 / SSE 订阅。

路由：
- GET  /messages            列表页（HTML）
- GET  /messages/stream     SSE 长连接（会员登录后浏览器自动连）
- POST /messages/{id}/read  标记已读（HTMX 友好，返回 204）
- GET  /api/messages/unread JSON：未读数（供初始渲染 badge）
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import Response, StreamingResponse

from app.core.db import get_session
from app.portals.client.deps import CurrentMember
from app.portals.client.templates import templates
from app.services import messages as msg_service

router = APIRouter()

_PAGE_SIZE = 20


@router.get("/messages", name="client.messages.list")
async def list_messages(
    request: Request,
    current: CurrentMember,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    only_unread: int = 0,
) -> Response:
    """站内信列表。"""
    assert current.id is not None
    page = max(page, 1)
    offset = (page - 1) * _PAGE_SIZE
    items, total = await msg_service.list_for_member(
        session,
        current.id,
        offset=offset,
        limit=_PAGE_SIZE,
        only_unread=bool(only_unread),
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    unread = await msg_service.count_unread(session, current.id)
    return templates.TemplateResponse(
        request,
        "client/messages/list.html",
        {
            "current_member": current,
            "items": items,
            "total": total,
            "unread": unread,
            "page": page,
            "total_pages": total_pages,
            "only_unread": bool(only_unread),
        },
    )


@router.post("/messages/{message_id}/read", name="client.messages.read")
async def mark_read(
    message_id: int,
    current: CurrentMember,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    assert current.id is not None
    await msg_service.mark_read(session, message_id, current.id)
    await session.commit()
    return Response(status_code=204)


@router.get("/api/messages/unread", name="client.messages.unread")
async def unread_count(
    current: CurrentMember,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> dict[str, int]:
    assert current.id is not None
    total = await msg_service.count_unread(session, current.id)
    return {"count": total}


@router.get("/messages/stream", name="client.messages.stream")
async def sse_stream(
    request: Request,
    current: CurrentMember,
) -> StreamingResponse:
    """SSE 长连接：服务端推站内信事件。

    - 客户端 `new EventSource('/messages/stream')`；
    - 连接建立后先发一条 `: connected` 注释；
    - 之后每有新消息推一条 `event: message` 事件；
    - 30s 无事件自动心跳防代理断链；
    - 客户端关页签 → asyncio 抛 CancelledError → 清理订阅。
    """
    assert current.id is not None
    member_id = current.id

    async def event_stream() -> AsyncIterator[str]:
        try:
            async for chunk in msg_service.subscribe(member_id):
                if await request.is_disconnected():
                    break
                yield chunk
        except asyncio.CancelledError:
            raise

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # 关闭 nginx 缓冲，保证实时推送
            "Connection": "keep-alive",
        },
    )
