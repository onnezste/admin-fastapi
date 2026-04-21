"""会员批量导入：CSV / XLSX → 预览 + 提交。

两阶段流程：
1. 预览：解析文件，逐行做字段校验（不触 DB），返回 `ImportPreview`：
   - ok_rows：已通过校验的 `MemberCreate` 列表；
   - errors：行号 + 报错信息；
   管理员在页面看到错误可以返工重传。
2. 提交：只入 ok_rows；每行独立 try/except，让个别失败不回滚整批。
   DB 端的唯一冲突（username/mobile/email 已存在）也算行错。

列头约定（大小写不敏感，中文、英文都认）：
- username / 用户名
- mobile / 手机号 / 手机
- email / 邮箱
- nickname / 昵称
- password / 密码（留空代表不设密码，后续走找回）
- points / 积分
- level_id / 等级ID

未知列忽略；至少要命中 `username / mobile / email` 之一。
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from dataclasses import dataclass, field

from openpyxl import load_workbook
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.member import MemberCreate
from app.services import member as member_service
from app.services.member import (
    MemberEmailTakenError,
    MemberMobileTakenError,
    MemberUsernameTakenError,
)

# 列名归一化：多种写法 → 标准 key
_HEADER_ALIASES: dict[str, str] = {
    "username": "username",
    "用户名": "username",
    "mobile": "mobile",
    "手机号": "mobile",
    "手机": "mobile",
    "email": "email",
    "邮箱": "email",
    "nickname": "nickname",
    "昵称": "nickname",
    "password": "password",
    "密码": "password",
    "points": "points",
    "积分": "points",
    "level_id": "level_id",
    "等级id": "level_id",
    "等级": "level_id",
}


@dataclass
class RowError:
    """单行错误：行号从 1 起，含表头为第 1 行。"""

    line: int
    message: str


@dataclass
class ImportPreview:
    """预览结果：打包后给模板渲染，或序列化到 hidden field 供二次提交。"""

    ok_rows: list[MemberCreate] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)


def parse_csv(content: bytes) -> list[dict[str, str]]:
    """解析 CSV 字节（自动兼容 BOM）→ 行 dict 列表。"""
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    return [dict(row) for row in reader]


def parse_xlsx(content: bytes) -> list[dict[str, str]]:
    """解析 XLSX 字节 → 行 dict 列表。仅取第一个 sheet。"""
    wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    ws = wb.active
    rows = ws.iter_rows(values_only=True)
    try:
        header_row = next(rows)
    except StopIteration:
        return []
    headers = [str(h).strip() if h is not None else "" for h in header_row]
    out: list[dict[str, str]] = []
    for row in rows:
        record: dict[str, str] = {}
        for idx, cell in enumerate(row):
            if idx >= len(headers) or not headers[idx]:
                continue
            value = "" if cell is None else str(cell).strip()
            record[headers[idx]] = value
        if any(v for v in record.values()):
            out.append(record)
    return out


def _normalize_keys(raw: dict[str, str]) -> dict[str, str]:
    """按别名表把列名归一化；未识别列忽略。空 value 过滤。"""
    out: dict[str, str] = {}
    for raw_key, value in raw.items():
        if raw_key is None:
            continue
        key = str(raw_key).strip().lower()
        canonical = _HEADER_ALIASES.get(key)
        if canonical is None:
            continue
        stripped = (value or "").strip()
        if stripped:
            out[canonical] = stripped
    return out


def build_preview(rows: Iterable[dict[str, str]]) -> ImportPreview:
    """逐行做 Pydantic 校验；累积 ok_rows / errors。"""
    preview = ImportPreview()
    for idx, raw in enumerate(rows, start=2):  # 第 1 行是表头
        normalized = _normalize_keys(raw)
        try:
            payload = MemberCreate.model_validate(normalized)
        except ValidationError as exc:
            first_err = exc.errors()[0]
            loc = ".".join(str(x) for x in first_err["loc"]) or "?"
            preview.errors.append(RowError(line=idx, message=f"{loc}: {first_err['msg']}"))
            continue
        preview.ok_rows.append(payload)
    return preview


async def commit_preview(
    session: AsyncSession,
    preview: ImportPreview,
    *,
    operator_id: int | None = None,
) -> tuple[int, list[RowError]]:
    """真正入库；冲突等单行错误收集到返回列表，不中断整体流程。

    调用方要在外层 commit / rollback。
    """
    extra_errors: list[RowError] = []
    inserted = 0
    for idx, payload in enumerate(preview.ok_rows, start=1):
        try:
            await member_service.create_member(session, payload, operator_id=operator_id)
            inserted += 1
        except (
            MemberUsernameTakenError,
            MemberMobileTakenError,
            MemberEmailTakenError,
        ) as exc:
            extra_errors.append(RowError(line=idx, message=str(exc)))
    return inserted, extra_errors
