"""数据导出：行迭代器 → CSV / XLSX 字节流。

支持两种格式：
- CSV：stdlib `csv`，带 UTF-8 BOM 便于 Excel 正确识别中文；
- XLSX：`openpyxl` 写内存 BytesIO，不依赖临时文件。

用法：
    rows = [["id","name"], ["1","张三"]]
    body, mime, filename = export_rows(rows, fmt="xlsx", basename="users")
    return Response(content=body, media_type=mime, headers={
        "Content-Disposition": f'attachment; filename="{filename}"',
    })

安全：文件名里的非法字符会被替换；不拼接来自用户输入的原始字符串。
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable, Sequence
from datetime import date, datetime
from typing import Literal

from openpyxl import Workbook

ExportFormat = Literal["csv", "xlsx"]

CSV_MIME = "text/csv; charset=utf-8"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

_SAFE_NAME_PATTERN = re.compile(r"[^\w\u4e00-\u9fff.\-]+")


def _sanitize_filename(name: str) -> str:
    """清洗文件名：仅保留字母数字、中日韩字符、常见符号。"""
    cleaned = _SAFE_NAME_PATTERN.sub("_", name).strip("._")
    return cleaned or "export"


def _stringify(value: object) -> str | int | float | bool | None:
    """把模型字段转成可写入 cell 的值；保留数字 / 布尔，其它 → str。

    注意：xlsx 里 None 写成空单元格；datetime 原生就被 openpyxl 支持。
    """
    if value is None:
        return None
    if isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, date | datetime):
        return value.isoformat()
    return str(value)


def export_rows(
    rows: Iterable[Sequence[object]],
    *,
    fmt: ExportFormat,
    basename: str,
    sheet_name: str = "Sheet1",
) -> tuple[bytes, str, str]:
    """把 rows 转成指定格式的二进制并返回 (body, mime, filename)。

    rows[0] 必须是表头（字符串序列）；其余为数据行。
    basename 不带扩展名；扩展名由 fmt 决定。
    """
    safe_base = _sanitize_filename(basename)

    if fmt == "csv":
        buf = io.StringIO()
        buf.write("\ufeff")  # BOM：让 Excel 正确识别 UTF-8 中文
        writer = csv.writer(buf)
        for row in rows:
            writer.writerow(["" if (v := _stringify(cell)) is None else v for cell in row])
        return (
            buf.getvalue().encode("utf-8"),
            CSV_MIME,
            f"{safe_base}.csv",
        )

    wb = Workbook(write_only=False)
    ws = wb.active
    ws.title = sheet_name[:31] or "Sheet1"  # Excel 限制 sheet 名 31 字符
    for row in rows:
        ws.append([_stringify(cell) for cell in row])
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue(), XLSX_MIME, f"{safe_base}.xlsx"
