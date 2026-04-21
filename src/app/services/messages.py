"""站内信业务编排 + 实时推送。

实时推送走 **SSE**：
- 一个会员登录期间至多维持一条 EventSource 长连接；
- 业务代码发消息 → 先入库，再 `publish(member_id, payload)` 往 Redis pub/sub 发一条；
- SSE endpoint 订阅 Redis `im:member:{id}` 频道，收到就 yield 给浏览器。

为什么不用 WebSocket：
- 只需服务端单向推（浏览器 → 服务器用普通 fetch 就够了）；
- SSE 原生自动重连、基于 HTTP 走 Cookie 鉴权零成本；
- 代理穿透友好（HTTP/1.1 长连接）。

广播消息：按每个在线会员一人一推，频道用 `im:broadcast`；每个 SSE 连接同时订阅
`im:member:{id}` 和 `im:broadcast`。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, or_, select

from app.core.redis import get_redis
from app.models.message import Message, MessageLevel, MessageRead

logger = structlog.get_logger(__name__)

_CHANNEL_MEMBER = "im:member:{member_id}"
_CHANNEL_BROADCAST = "im:broadcast"


@dataclass
class MessageEvent:
    """一条推送事件的最小数据结构。前端只需要能显示 + 引流。"""

    id: int
    title: str
    level: str
    link_url: str | None = None

    def to_json(self) -> str:
        return json.dumps(
            {"id": self.id, "title": self.title, "level": self.level, "link_url": self.link_url},
            ensure_ascii=False,
        )


# ---------- 写入 + 推送 ----------


async def send_to_member(
    session: AsyncSession,
    *,
    recipient_id: int,
    title: str,
    body: str,
    level: MessageLevel = MessageLevel.INFO,
    link_url: str | None = None,
    operator_id: int | None = None,
) -> Message:
    """点对点发站内信：入库 + pub。调用方负责 commit。"""
    msg = Message(
        recipient_id=recipient_id,
        broadcast=False,
        title=title,
        body=body,
        level=level,
        link_url=link_url,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(msg)
    await session.flush()
    assert msg.id is not None
    await _publish(
        _CHANNEL_MEMBER.format(member_id=recipient_id),
        MessageEvent(id=msg.id, title=title, level=level.value, link_url=link_url),
    )
    return msg


async def send_broadcast(
    session: AsyncSession,
    *,
    title: str,
    body: str,
    level: MessageLevel = MessageLevel.INFO,
    link_url: str | None = None,
    operator_id: int | None = None,
) -> Message:
    """发广播：所有会员都能收到。"""
    msg = Message(
        recipient_id=None,
        broadcast=True,
        title=title,
        body=body,
        level=level,
        link_url=link_url,
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(msg)
    await session.flush()
    assert msg.id is not None
    await _publish(
        _CHANNEL_BROADCAST,
        MessageEvent(id=msg.id, title=title, level=level.value, link_url=link_url),
    )
    return msg


async def _publish(channel: str, event: MessageEvent) -> None:
    """把事件发到 Redis；Redis 故障时降级为 log.warn，不影响落库。"""
    try:
        redis = get_redis()
        await redis.publish(channel, event.to_json())
    except Exception as exc:
        logger.warning("im.publish_failed", channel=channel, error=str(exc))


# ---------- 查询 + 标记已读 ----------


async def list_for_member(
    session: AsyncSession,
    member_id: int,
    *,
    offset: int = 0,
    limit: int = 20,
    only_unread: bool = False,
) -> tuple[list[Message], int]:
    """查会员可见消息（定向 + 未读广播 + 已读广播）。按时间倒序。"""
    base = select(Message).where(
        col(Message.deleted_at).is_(None),
        or_(
            Message.recipient_id == member_id,
            col(Message.broadcast).is_(True),
        ),
    )
    if only_unread:
        # 定向未读：recipient_id=member_id AND read_at IS NULL
        # 广播未读：broadcast=True 且没有 MessageRead 记录
        read_broadcast_ids = select(MessageRead.message_id).where(
            MessageRead.member_id == member_id,
        )
        base = base.where(
            or_(
                col(Message.recipient_id) == member_id,
                col(Message.broadcast).is_(True),
            )
        ).where(
            or_(
                # 定向未读
                (col(Message.recipient_id) == member_id) & col(Message.read_at).is_(None),
                # 广播未读
                col(Message.broadcast).is_(True) & col(Message.id).notin_(read_broadcast_ids),
            )
        )

    total_stmt = select(func.count()).select_from(base.subquery())
    total = int((await session.execute(total_stmt)).scalar_one())
    rows_stmt = base.order_by(col(Message.created_at).desc()).offset(offset).limit(limit)
    items = list((await session.execute(rows_stmt)).scalars().all())
    return items, total


async def count_unread(session: AsyncSession, member_id: int) -> int:
    """统计会员未读数（定向 + 广播）。"""
    _, total = await list_for_member(session, member_id, only_unread=True, limit=0, offset=0)
    return total


async def mark_read(session: AsyncSession, message_id: int, member_id: int) -> bool:
    """把指定消息标记为该会员已读；返回是否真的变更了状态。

    对定向消息：更新 read_at；
    对广播消息：插一条 MessageRead 记录（幂等，已存在返回 False）。
    """
    msg = await session.get(Message, message_id)
    if msg is None or msg.deleted_at is not None:
        return False

    if msg.broadcast:
        exists_stmt = select(MessageRead.id).where(
            MessageRead.message_id == message_id,
            MessageRead.member_id == member_id,
        )
        if (await session.execute(exists_stmt)).scalar_one_or_none() is not None:
            return False
        session.add(
            MessageRead(
                message_id=message_id,
                member_id=member_id,
                read_at=datetime.now(UTC),
            )
        )
        await session.flush()
        return True

    if msg.recipient_id != member_id:
        return False
    if msg.read_at is not None:
        return False
    msg.read_at = datetime.now(UTC)
    session.add(msg)
    await session.flush()
    return True


# ---------- SSE 订阅 ----------


async def subscribe(member_id: int) -> AsyncIterator[str]:
    """订阅该会员频道 + 广播频道，yield SSE 格式的字节串。

    退出条件：客户端断开（由上层 StreamingResponse 抛 CancelledError）。
    """
    redis = get_redis()
    pubsub = redis.pubsub()
    channels = [_CHANNEL_MEMBER.format(member_id=member_id), _CHANNEL_BROADCAST]
    await pubsub.subscribe(*channels)
    logger.info("im.sse.subscribed", member_id=member_id, channels=channels)
    try:
        # 初次连接先打个招呼，浏览器才知道连接活了
        yield ": connected\n\n"
        while True:
            msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=30)
            if msg is None:
                # 30s 无消息就发一个 heartbeat 注释行，防止代理把连接当成死链断掉
                yield ": keep-alive\n\n"
                continue
            data = msg.get("data")
            if isinstance(data, bytes):
                data = data.decode("utf-8")
            if not isinstance(data, str):
                continue
            yield f"event: message\ndata: {data}\n\n"
    except asyncio.CancelledError:
        logger.info("im.sse.cancelled", member_id=member_id)
        raise
    finally:
        with _SuppressRedisErrors():
            await pubsub.unsubscribe(*channels)
        with _SuppressRedisErrors():
            await pubsub.aclose()  # type: ignore[no-untyped-call]


class _SuppressRedisErrors:
    """Redis 清理异常不应掩盖主流程取消/退出异常。"""

    def __enter__(self) -> None:
        return None

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: object,
    ) -> bool:
        return exc_type is not None and issubclass(exc_type, Exception)
