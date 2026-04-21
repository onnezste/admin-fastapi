# 二开指南 / Development Guide

**本文档面向二次开发者（含 AI agent）**。读完后你应当能独立地向脚手架里新增业务模块、通过所有质量门、并让它在 admin 后台 + JSON API 两处都工作正常。

> **文档阅读策略（AI）**：本文档按"心智模型 → 分层职责 → 端到端 walkthrough → 单点专题"分层组织。第一次阅读请完整读一遍；后续做具体任务时跳到相应专题即可。每条规则都是**硬性**，违反会被 lint/test/mypy 挡住；凡是带"**Why:**"的说明是原因，带"**How to apply:**"是应用场景。

---

## 目录

1. [心智模型](#心智模型)
2. [硬性约定（不可违反）](#硬性约定不可违反)
3. [分层职责](#分层职责)
4. [端到端 Walkthrough：新增一个 Book 模块](#端到端-walkthrough新增一个-book-模块)
5. [权限与菜单接入](#权限与菜单接入)
6. [前端（HTMX + Alpine + Jinja）](#前端htmx--alpine--jinja)
7. [模板 Macro 速查](#模板-macro-速查)
8. [测试编写](#测试编写)
9. [Alembic 迁移](#alembic-迁移)
10. [异步任务（Taskiq）](#异步任务taskiq)
11. [定时任务（Scheduler）](#定时任务scheduler)
12. [通知系统](#通知系统)
13. [站内信（SSE）](#站内信sse)
14. [系统事件 Hook](#系统事件-hook)
15. [限流 / 缓存](#限流--缓存)
16. [审计日志](#审计日志)
17. [国际化 (i18n)](#国际化-i18n)
18. [CSRF / 表单](#csrf--表单)
19. [文件上传](#文件上传)
20. [质量门 & 本地调试](#质量门--本地调试)
21. [常见陷阱（Pitfalls）](#常见陷阱pitfalls)

---

## 心智模型

### 1. 三层（严格单向依赖）

```
portals/  ←── API / SSR 表现层，无业务规则
services/  ←── 业务编排（组合多个 repo、跨聚合规则、异常、审计）
repositories/  ←── 数据访问（SQL 查询、软删、唯一性判断）
models/  ←── ORM 表映射（含字段注释、约束）
```

**Rule**：只允许**上层 import 下层**。services 不能 import portals，repositories 不能 import services，models 不能 import 任何上层。违反 = 代码 review 必挂。

### 2. 两个 Portal（共享业务层）

```
portals/admin/   ← 后台管理（/admin/*，JWT Cookie scope=admin）
portals/client/  ← C 端门户（根路径，JWT Cookie scope=member）
api/v1/          ← JSON REST（给移动端 / SPA / 第三方）
```

**Rule**：portal 层独立实现各自的 `deps.py`、`views/*.py`、`templates/<portal>/*`；**但调用的 services / repositories / models 必须同一套**。后台改一次业务逻辑，C 端和 API 同步更新。

### 3. 请求生命周期（简化）

```
HTTP 请求
  └─ Middleware 栈（request_id → access_log → security_headers → csrf → 路由）
     └─ Dependency Injection（get_session / get_admin_user / require_perm ...）
        └─ View/Endpoint 函数
           └─ Service（业务编排）
              └─ Repository（数据访问）
                 └─ DB / Redis
           └─ [可选] 异步 Taskiq 任务入队
           └─ [可选] 审计日志写入
  └─ 响应（HTML for portal / JSON for API）
```

### 4. 数据流方向

- **读**：View → Service → Repository → DB，每层只做自己该做的事
- **写**：View 收 Pydantic schema → Service 校验 + 调 repo + 写审计 → commit 由 View 统一 `await session.commit()`（**Service 不 commit**）

### 5. 异常策略

| 层 | 抛什么 | 谁捕 |
|---|---|---|
| repository | SQLAlchemy 原生异常 | service |
| service | 自定义业务异常（`UsernameTakenError` 等） | view / endpoint |
| view (SSR) | 接异常 → 回渲模板 + `error` 字段；成功 → RedirectResponse 302 | FastAPI |
| endpoint (API) | 接异常 → `HTTPException(status_code=...)` | FastAPI |

**Rule**：**严禁**在 service 里抛 `HTTPException` —— 那把 portal 和 HTTP 绑死，API 层无法复用。

---

## 硬性约定（不可违反）

这些规则由 CI（ruff / mypy / pytest）强制。违反 = PR 合不进 main。

### 代码风格

1. **Python 3.13**，类型提示完整：`dict[str, int]` 不是 `Dict`；`int | None` 不是 `Optional[int]`
2. **所有 async I/O**：不允许在 `async def` 里调同步阻塞（DB / HTTP / 文件读）
3. **严禁 `print`**：统一走 `structlog.get_logger(__name__)`
4. **严禁裸 `except` / `except Exception: pass`**
5. **严禁硬编码密钥 / URL / 业务枚举值**：进 `app.core.config.Settings` 或 `models/<x>.py` 枚举
6. **命名**：`snake_case` 变量 / 函数，`PascalCase` 类，`SCREAMING_SNAKE_CASE` 常量
7. **行宽** 100 字符（由 ruff 强制）

### 注释 / 文档

1. **所有 model 字段必须有中文 description**（SQLModel `Field(description=...)`）
2. **所有 public 函数 / 类**写简短中文 docstring（说"做什么、为什么、异常"）
3. **不写废话注释**：`# 保存用户` 这种删掉；只在"含义不能从命名看出"时写
4. **不留注释掉的旧代码**（ruff `ERA` 规则挡）

### DB / 迁移

1. **所有业务表继承 `AuditedModel`**（`src/app/models/base.py`），自带 `id` / `created_at` / `updated_at` / `created_by_id` / `updated_by_id` / `deleted_at`
2. **软删**：通过 `deleted_at = datetime.now(UTC)`，repo 查询显式 `.where(col(X.deleted_at).is_(None))`
3. **所有迁移必须 `upgrade` + `downgrade` 都能跑**
4. **新增字段 / 表 = Alembic 迁移**（`make db-revision MSG="..."`），**绝不**手改 DB

### 安全

1. **所有 SSR 表单** 必须带 `<input type="hidden" name="csrf_token" value="{{ csrf_token }}">`
2. **unsafe HTTP（POST/PUT/DELETE）** 默认被 CSRF middleware 挡，除非路径在豁免表
3. **密码一律 argon2id 哈希**（`hash_password(...)`），明文永远不落库
4. **JWT 承载**：SSR 走 HttpOnly Cookie，API 走 Bearer header
5. **输入**：一律走 Pydantic schema 校验，**严禁直接信任 Form / query 原始值**

### 提交

1. **一个 commit 只做一件事**
2. **主题 ≤ 72 字符，动词开头，中英均可**
3. **Body 解释"为什么"**（"是什么" diff 自带）
4. **`make check` 必须全绿才能 push**

---

## 分层职责

### models/

**职责**：定义数据表 + 字段约束 + 枚举。

**约定**：
- 继承 `AuditedModel`（除非明确要裸表如 `casbin_rule`）
- 每字段 `description=` 写中文说明
- 枚举用 `IntEnum`（status 等可排序）或 `StrEnum`（level 等人读）

**示例**：
```python
# src/app/models/book.py
from enum import IntEnum
from sqlalchemy import BigInteger
from sqlmodel import Field
from app.models.base import AuditedModel


class BookStatus(IntEnum):
    """图书状态。"""
    DRAFT = 0       # 草稿
    PUBLISHED = 1   # 已发布
    ARCHIVED = 2    # 已归档


class Book(AuditedModel, table=True):
    """图书条目。"""
    __tablename__ = "books"

    title: str = Field(max_length=255, index=True, description="书名；1-255 字符")
    author: str = Field(max_length=128, description="作者；冗余存，避免多表 join")
    isbn: str | None = Field(
        default=None, max_length=20, unique=True, index=True,
        description="ISBN；允许为空，某些内部出版物无 ISBN",
    )
    price_cents: int = Field(
        default=0, ge=0, sa_type=BigInteger,
        description="定价（分）；用整数避免浮点精度问题",
    )
    status: BookStatus = Field(
        default=BookStatus.DRAFT, index=True,
        description="0=草稿 / 1=已发布 / 2=已归档",
    )
```

**注册**：在 `src/app/models/__init__.py` 的 import 块里加 `book,`，否则 Alembic autogenerate 发现不了。

### schemas/

**职责**：API 入参 / 出参的 Pydantic 模型。和 ORM 严格分离。

**约定**：
- `<Entity>Create` / `<Entity>Update` / `<Entity>Out`
- `Update` 所有字段默认 None（支持 PATCH 语义，`model_dump(exclude_unset=True)`）
- `Out` 加 `model_config = ConfigDict(from_attributes=True)` 让它能从 ORM 实例构造

**示例**：
```python
# src/app/schemas/book.py
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from app.models.book import BookStatus


class BookCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=255)
    author: str = Field(min_length=1, max_length=128)
    isbn: str | None = Field(default=None, max_length=20)
    price_cents: int = Field(default=0, ge=0)
    status: BookStatus = Field(default=BookStatus.DRAFT)


class BookUpdate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str | None = Field(default=None, min_length=1, max_length=255)
    author: str | None = Field(default=None, max_length=128)
    isbn: str | None = Field(default=None, max_length=20)
    price_cents: int | None = Field(default=None, ge=0)
    status: BookStatus | None = Field(default=None)


class BookOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    author: str
    isbn: str | None
    price_cents: int
    status: BookStatus
    created_at: datetime
    updated_at: datetime
```

### repositories/

**职责**：原子的 SQL 查询。**不写业务规则**（那是 service 的事）。

**约定**：
- 纯函数（接 `session` + 参数，返数据）
- 软删显式过滤：`.where(col(X.deleted_at).is_(None))`
- 分页返 `(items, total)` 元组
- 不调用 `session.commit()`

**示例**：
```python
# src/app/repositories/book.py
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import func
from sqlmodel import col, or_, select
from app.models.book import Book, BookStatus


async def get_by_id(session: AsyncSession, book_id: int) -> Book | None:
    stmt = select(Book).where(Book.id == book_id, col(Book.deleted_at).is_(None))
    return (await session.execute(stmt)).scalar_one_or_none()


async def isbn_exists(
    session: AsyncSession, isbn: str, *, exclude_id: int | None = None
) -> bool:
    stmt = select(Book.id).where(Book.isbn == isbn)
    if exclude_id is not None:
        stmt = stmt.where(Book.id != exclude_id)
    return (await session.execute(stmt)).first() is not None


async def list_paginated(
    session: AsyncSession,
    *,
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status: BookStatus | None = None,
) -> tuple[list[Book], int]:
    base = select(Book).where(col(Book.deleted_at).is_(None))
    if keyword:
        p = f"%{keyword}%"
        base = base.where(or_(col(Book.title).ilike(p), col(Book.author).ilike(p)))
    if status is not None:
        base = base.where(Book.status == status)
    total = int(
        (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    )
    rows = (
        await session.execute(base.order_by(col(Book.id).desc()).offset(offset).limit(limit))
    ).scalars().all()
    return list(rows), total


async def soft_delete(session: AsyncSession, book: Book) -> None:
    from datetime import UTC, datetime
    book.deleted_at = datetime.now(UTC)
    session.add(book)
```

### services/

**职责**：业务编排。组合多个 repo、跨聚合规则、异常定义、审计写入。

**约定**：
- 定义 `<Entity>ServiceError` 基类 + 具体子异常
- 不 commit（留给 view / endpoint）
- 不抛 `HTTPException`（那把 portal 绑死）
- 写审计走 `app.services.audit.log()` 或 `audit_diff.log_change()`

**示例**：
```python
# src/app/services/book.py
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.book import Book
from app.repositories import book as book_repo
from app.schemas.book import BookCreate, BookUpdate
from app.services.audit_diff import log_change, snapshot


class BookServiceError(Exception):
    """Book 服务层异常基类。"""


class IsbnTakenError(BookServiceError):
    def __init__(self, isbn: str) -> None:
        super().__init__(f"ISBN {isbn!r} 已存在")


class BookNotFoundError(BookServiceError):
    def __init__(self, book_id: int) -> None:
        super().__init__(f"图书 {book_id} 不存在")


async def create_book(
    session: AsyncSession,
    payload: BookCreate,
    *,
    operator_id: int | None = None,
) -> Book:
    """创建图书；ISBN 唯一校验。"""
    if payload.isbn and await book_repo.isbn_exists(session, payload.isbn):
        raise IsbnTakenError(payload.isbn)
    book = Book(
        **payload.model_dump(),
        created_by_id=operator_id,
        updated_by_id=operator_id,
    )
    session.add(book)
    await session.flush()
    await log_change(
        session,
        action="book.create",
        target_type="book",
        target_id=book.id,
        before=None,
        after=snapshot(book),
        actor_user_id=operator_id,
    )
    return book


async def update_book(
    session: AsyncSession,
    book_id: int,
    payload: BookUpdate,
    *,
    operator_id: int | None = None,
) -> Book:
    book = await book_repo.get_by_id(session, book_id)
    if book is None:
        raise BookNotFoundError(book_id)
    before = snapshot(book)
    updates = payload.model_dump(exclude_unset=True)
    if "isbn" in updates and updates["isbn"] and await book_repo.isbn_exists(
        session, updates["isbn"], exclude_id=book_id
    ):
        raise IsbnTakenError(updates["isbn"])
    for field, value in updates.items():
        setattr(book, field, value)
    book.updated_by_id = operator_id
    session.add(book)
    await session.flush()
    await log_change(
        session,
        action="book.update",
        target_type="book",
        target_id=book.id,
        before=before,
        after=snapshot(book),
        actor_user_id=operator_id,
    )
    return book


async def delete_book(
    session: AsyncSession,
    book_id: int,
    *,
    operator_id: int | None = None,
) -> None:
    book = await book_repo.get_by_id(session, book_id)
    if book is None:
        raise BookNotFoundError(book_id)
    before = snapshot(book)
    await book_repo.soft_delete(session, book)
    book.updated_by_id = operator_id
    await log_change(
        session,
        action="book.delete",
        target_type="book",
        target_id=book.id,
        before=before,
        after=snapshot(book),
        actor_user_id=operator_id,
    )
```

### api/v1/endpoints/

**职责**：JSON REST endpoint。入参走 schema，出参走 schema。

**约定**：
- 每个模块一个文件，单独 `APIRouter(prefix="/xxx")`
- 在 `app/api/v1/__init__.py` 里 include 进 `v1_router`
- 认证用 `CurrentUser` / `CurrentMember` 依赖

**示例**：
```python
# src/app/api/v1/endpoints/books.py
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser
from app.core.db import get_session
from app.models.book import BookStatus
from app.repositories import book as book_repo
from app.schemas.book import BookCreate, BookOut, BookUpdate
from app.services import book as book_service
from app.services.book import BookNotFoundError, IsbnTakenError

router = APIRouter(prefix="/books", tags=["books"])


@router.post("", response_model=BookOut, status_code=status.HTTP_201_CREATED)
async def create(
    payload: BookCreate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookOut:
    try:
        book = await book_service.create_book(session, payload, operator_id=current.id)
    except IsbnTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return BookOut.model_validate(book)


@router.get("/{book_id}", response_model=BookOut)
async def get(
    book_id: int,
    _current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookOut:
    book = await book_repo.get_by_id(session, book_id)
    if book is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="图书不存在")
    return BookOut.model_validate(book)


@router.get("", response_model=dict)
async def list_books(
    _current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    offset: int = 0,
    limit: int = 20,
    keyword: str | None = None,
    status_filter: BookStatus | None = None,
) -> dict:
    items, total = await book_repo.list_paginated(
        session, offset=offset, limit=limit, keyword=keyword, status=status_filter,
    )
    return {
        "items": [BookOut.model_validate(b).model_dump(mode="json") for b in items],
        "total": total, "offset": offset, "limit": limit,
    }


@router.patch("/{book_id}", response_model=BookOut)
async def update(
    book_id: int,
    payload: BookUpdate,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> BookOut:
    try:
        book = await book_service.update_book(session, book_id, payload, operator_id=current.id)
    except BookNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except IsbnTakenError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return BookOut.model_validate(book)


@router.delete("/{book_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(
    book_id: int,
    current: CurrentUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> None:
    try:
        await book_service.delete_book(session, book_id, operator_id=current.id)
    except BookNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    await session.commit()
```

### portals/admin/views/

**职责**：SSR 页面。表单 POST + 302 Redirect + 模板渲染。

**约定**：
- 每页一个 view 函数
- `router = APIRouter(prefix="/xxx", dependencies=[Depends(admin_require_perm("module:code"))])`
- 成功 → `RedirectResponse("/admin/xxx", status_code=302)`
- 失败 → 回渲模板带 `error` + `form` dict

见 [Walkthrough](#端到端-walkthrough新增一个-book-模块) 小节的完整例子。

---

## 端到端 Walkthrough：新增一个 Book 模块

**目标**：零基础从头加一个"图书管理"模块，后台 CRUD + API CRUD + 列表搜索 + 权限接入 + 审计 + 测试。

**前置条件**：已跑通 `make install` + `make up` + `make db-migrate` + `make seed`，能访问 http://localhost:8030/admin/login 用 `admin` / `admin123` 登录。

### Step 1：模型 + 迁移

创建 `src/app/models/book.py`（见 [models/](#models) 小节示例）。

注册到 `src/app/models/__init__.py`：
```python
from app.models import (
    audit_log,
    book,  # ← 加这一行
    config,
    ...
)
```

生成迁移：
```bash
make db-revision MSG="add books table"
# 检查 alembic/versions/xxx_add_books_table.py 是否正确
make db-migrate
```

### Step 2：Schemas / Repository / Service

按上面的示例创建：
- `src/app/schemas/book.py`
- `src/app/repositories/book.py`
- `src/app/services/book.py`

### Step 3：JSON API

创建 `src/app/api/v1/endpoints/books.py`（见 [api/v1/endpoints/](#apiv1endpoints) 示例）。

挂到路由，编辑 [src/app/api/v1/__init__.py](../src/app/api/v1/__init__.py)：
```python
from app.api.v1.endpoints import (
    auth, books, configs, ...  # 加 books
)
...
v1_router.include_router(books.router)
```

### Step 4：Admin SSR 视图

```python
# src/app/portals/admin/views/books.py
from typing import Annotated
from fastapi import APIRouter, Depends, Form, Request
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import RedirectResponse, Response

from app.api.query import BlankToNone, OptionalStr
from app.core.db import get_session
from app.models.book import BookStatus
from app.portals.admin.deps import AdminUser, admin_require_perm
from app.portals.admin.redirects import admin_redirect
from app.portals.admin.templates import templates
from app.portals.flash import flash
from app.repositories import book as book_repo
from app.schemas.book import BookCreate, BookUpdate
from app.services import book as book_service
from app.services.book import BookNotFoundError, IsbnTakenError

router = APIRouter(
    prefix="/books",
    dependencies=[Depends(admin_require_perm("system:book"))],
)

OptionalBookStatus = Annotated[BookStatus | None, BlankToNone]
_PAGE_SIZE = 20


@router.get("", name="admin.books.list")
async def list_books(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    page: int = 1,
    keyword: OptionalStr = None,
    status_filter: OptionalBookStatus = None,
) -> Response:
    page = max(page, 1)
    items, total = await book_repo.list_paginated(
        session, offset=(page - 1) * _PAGE_SIZE, limit=_PAGE_SIZE,
        keyword=keyword, status=status_filter,
    )
    total_pages = max(1, (total + _PAGE_SIZE - 1) // _PAGE_SIZE)
    return templates.TemplateResponse(
        request,
        "admin/books/list.html",
        {
            "current_user": current,
            "items": items, "total": total,
            "page": page, "total_pages": total_pages,
            "keyword": keyword or "", "status_filter": status_filter,
            "BookStatus": BookStatus,
        },
    )


@router.get("/new", name="admin.books.new")
async def new_form(request: Request, current: AdminUser) -> Response:
    return templates.TemplateResponse(
        request,
        "admin/books/form.html",
        {
            "current_user": current, "mode": "new", "book": None,
            "form": {"price_cents": 0, "status": int(BookStatus.DRAFT)},
            "error": None, "BookStatus": BookStatus,
        },
    )


@router.post("/new", name="admin.books.create")
async def create_submit(
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    title: Annotated[str, Form(min_length=1, max_length=255)],
    author: Annotated[str, Form(min_length=1, max_length=128)],
    isbn: Annotated[str, Form(max_length=20)] = "",
    price_cents: Annotated[int, Form(ge=0)] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(BookStatus.DRAFT),
) -> Response:
    form_data = {
        "title": title, "author": author, "isbn": isbn,
        "price_cents": price_cents, "status": status_value,
    }
    try:
        payload = BookCreate(
            title=title, author=author, isbn=isbn or None,
            price_cents=price_cents, status=BookStatus(status_value),
        )
        await book_service.create_book(session, payload, operator_id=current.id)
    except (IsbnTakenError, ValueError) as exc:
        return templates.TemplateResponse(
            request, "admin/books/form.html",
            {
                "current_user": current, "mode": "new", "book": None,
                "form": form_data, "error": str(exc), "BookStatus": BookStatus,
            }, status_code=400,
        )
    await session.commit()
    response = RedirectResponse("/admin/books", status_code=302)
    flash(response, "success", "图书已创建")
    return response


@router.get("/{book_id}/edit", name="admin.books.edit")
async def edit_form(
    book_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    book = await book_repo.get_by_id(session, book_id)
    if book is None:
        return admin_redirect("/admin/books", error="图书不存在")
    return templates.TemplateResponse(
        request, "admin/books/form.html",
        {
            "current_user": current, "mode": "edit", "book": book,
            "form": {
                "title": book.title, "author": book.author,
                "isbn": book.isbn or "", "price_cents": book.price_cents,
                "status": int(book.status),
            },
            "error": None, "BookStatus": BookStatus,
        },
    )


@router.post("/{book_id}/edit", name="admin.books.update")
async def update_submit(
    book_id: int,
    request: Request,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
    title: Annotated[str, Form(min_length=1, max_length=255)],
    author: Annotated[str, Form(min_length=1, max_length=128)],
    isbn: Annotated[str, Form(max_length=20)] = "",
    price_cents: Annotated[int, Form(ge=0)] = 0,
    status_value: Annotated[int, Form(alias="status")] = int(BookStatus.DRAFT),
) -> Response:
    form_data = {
        "title": title, "author": author, "isbn": isbn,
        "price_cents": price_cents, "status": status_value,
    }
    try:
        payload = BookUpdate(
            title=title, author=author, isbn=isbn or None,
            price_cents=price_cents, status=BookStatus(status_value),
        )
        await book_service.update_book(session, book_id, payload, operator_id=current.id)
    except (BookNotFoundError, IsbnTakenError, ValueError) as exc:
        book = await book_repo.get_by_id(session, book_id)
        return templates.TemplateResponse(
            request, "admin/books/form.html",
            {
                "current_user": current, "mode": "edit", "book": book,
                "form": form_data, "error": str(exc), "BookStatus": BookStatus,
            }, status_code=400,
        )
    await session.commit()
    response = RedirectResponse("/admin/books", status_code=302)
    flash(response, "success", "图书已更新")
    return response


@router.post("/{book_id}/delete", name="admin.books.delete")
async def delete_submit(
    book_id: int,
    current: AdminUser,
    session: Annotated[AsyncSession, Depends(get_session)],
) -> Response:
    import contextlib
    with contextlib.suppress(BookNotFoundError):
        await book_service.delete_book(session, book_id, operator_id=current.id)
    await session.commit()
    return RedirectResponse("/admin/books", status_code=302)
```

挂到路由 [src/app/portals/admin/__init__.py](../src/app/portals/admin/__init__.py)：
```python
from app.portals.admin.views import (
    account, audit_logs, auth, books,  # ← 加
    ...
)
...
admin_router.include_router(books.router)
```

### Step 5：模板

创建 `templates/admin/books/` 目录。

**list.html**（列表页）：
```html
{% extends "admin/_layout.html" %}
{% from "_shared/_macros.html" import pagination, empty_row %}

{% block page_title %}图书管理{% endblock %}

{% block content %}
<div class="space-y-4">
    <div class="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-center justify-between gap-4 flex-wrap">
        <form method="get" action="/admin/books" class="flex items-center gap-2">
            <input type="text" name="keyword" value="{{ keyword }}" placeholder="书名 / 作者"
                class="rounded-lg border border-slate-300 px-3 py-2 text-sm w-60">
            <select name="status_filter" class="rounded-lg border border-slate-300 px-3 py-2 text-sm">
                <option value="">全部状态</option>
                <option value="0" {% if status_filter == BookStatus.DRAFT %}selected{% endif %}>草稿</option>
                <option value="1" {% if status_filter == BookStatus.PUBLISHED %}selected{% endif %}>已发布</option>
                <option value="2" {% if status_filter == BookStatus.ARCHIVED %}selected{% endif %}>已归档</option>
            </select>
            <button type="submit" class="rounded-lg bg-slate-900 text-white px-4 py-2 text-sm font-medium">搜索</button>
        </form>
        <a href="/admin/books/new" class="rounded-lg bg-brand-600 text-white px-4 py-2 text-sm font-semibold hover:bg-brand-700">+ 新建图书</a>
    </div>

    <div class="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-sm">
        <table class="w-full text-sm">
            <thead class="bg-slate-50 text-slate-600 text-left">
                <tr>
                    <th class="px-4 py-3 font-medium">ID</th>
                    <th class="px-4 py-3 font-medium">书名</th>
                    <th class="px-4 py-3 font-medium">作者</th>
                    <th class="px-4 py-3 font-medium">ISBN</th>
                    <th class="px-4 py-3 font-medium">定价</th>
                    <th class="px-4 py-3 font-medium">状态</th>
                    <th class="px-4 py-3 font-medium text-right">操作</th>
                </tr>
            </thead>
            <tbody class="divide-y divide-slate-100">
                {% for b in items %}
                <tr class="hover:bg-slate-50">
                    <td class="px-4 py-3 text-slate-500">{{ b.id }}</td>
                    <td class="px-4 py-3 font-medium text-slate-900">{{ b.title }}</td>
                    <td class="px-4 py-3">{{ b.author }}</td>
                    <td class="px-4 py-3 font-mono text-xs">{{ b.isbn or '—' }}</td>
                    <td class="px-4 py-3">¥ {{ "%.2f" % (b.price_cents / 100) }}</td>
                    <td class="px-4 py-3">
                        {% if b.status == BookStatus.PUBLISHED %}
                            <span class="inline-flex px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 text-xs">已发布</span>
                        {% elif b.status == BookStatus.DRAFT %}
                            <span class="inline-flex px-2 py-0.5 rounded-full bg-slate-100 text-slate-600 text-xs">草稿</span>
                        {% else %}
                            <span class="inline-flex px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 text-xs">已归档</span>
                        {% endif %}
                    </td>
                    <td class="px-4 py-3 text-right space-x-2">
                        <a href="/admin/books/{{ b.id }}/edit" class="text-brand-600 hover:text-brand-800">编辑</a>
                        <form method="post" action="/admin/books/{{ b.id }}/delete" class="inline"
                            onsubmit="return confirm('确定删除《{{ b.title }}》？');">
                            <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
                            <button type="submit" class="text-red-600 hover:text-red-800">删除</button>
                        </form>
                    </td>
                </tr>
                {% else %}
                {{ empty_row(7) }}
                {% endfor %}
            </tbody>
        </table>
    </div>

    {{ pagination(page, total_pages, "/admin/books", "?keyword=" ~ keyword) }}
</div>
{% endblock %}
```

**form.html**（新建/编辑表单）：
```html
{% extends "admin/_layout.html" %}
{% from "_shared/_macros.html" import form_field, error_banner %}

{% block page_title %}{{ "新建图书" if mode == "new" else "编辑图书" }}{% endblock %}

{% block content %}
<div class="max-w-2xl">
    <div class="bg-white rounded-xl border border-slate-200 p-6 shadow-sm">
        {{ error_banner(error) }}
        <form method="post" action="{{ '/admin/books/new' if mode == 'new' else '/admin/books/' ~ book.id ~ '/edit' }}" class="space-y-4">
            <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
            {{ form_field("title", "书名", value=form.title|default(""), required=True, maxlength=255) }}
            {{ form_field("author", "作者", value=form.author|default(""), required=True, maxlength=128) }}
            {{ form_field("isbn", "ISBN", value=form.isbn|default(""), maxlength=20, hint="可选，唯一") }}
            {{ form_field("price_cents", "定价（分）", value=form.price_cents|default(0), type="number") }}
            <div>
                <label class="block text-sm font-medium text-slate-700 mb-1">状态</label>
                <select name="status" class="block w-full rounded-lg border border-slate-300 px-3 py-2">
                    <option value="0" {% if form.status == 0 %}selected{% endif %}>草稿</option>
                    <option value="1" {% if form.status == 1 %}selected{% endif %}>已发布</option>
                    <option value="2" {% if form.status == 2 %}selected{% endif %}>已归档</option>
                </select>
            </div>
            <div class="flex items-center gap-3 pt-2">
                <button type="submit" class="rounded-lg bg-brand-600 text-white px-5 py-2 text-sm font-semibold hover:bg-brand-700">
                    {{ "创建" if mode == "new" else "保存" }}
                </button>
                <a href="/admin/books" class="rounded-lg border border-slate-300 px-5 py-2 text-sm hover:bg-slate-50">取消</a>
            </div>
        </form>
    </div>
</div>
{% endblock %}
```

### Step 6：权限 / 菜单 / 侧边栏

编辑 [scripts/seed.py](../scripts/seed.py) 的 `_MENU_BLUEPRINT`：

```python
{
    "code": "system:book",
    "name": "图书管理",
    "type": "MENU",
    "parent_code": "content",  # 或别的 DIRECTORY
    "path": "/admin/books",
    "icon": "book",
    "sort_order": 55,
},
```

并在 admin / operator 角色的 `menus` 列表里加 `"system:book"`。

重跑 seed（已有记录会跳过，新记录会插入）：
```bash
make seed
```

编辑 [templates/admin/_layout.html](../templates/admin/_layout.html) 侧边栏，在"内容运营"分组下加：
```html
<a href="/admin/books" class="flex items-center gap-3 px-3 py-2 rounded-lg hover:bg-slate-800 transition">
    <span class="text-slate-400">●</span>
    <span>图书管理</span>
</a>
```

### Step 7：测试

创建 `tests/integration/test_books.py`：
```python
"""Book API 集成测试。"""
import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from tests.factories import user_factory


@pytest.fixture
async def auth_headers(client: AsyncClient, db_session: AsyncSession) -> dict[str, str]:
    """快速登录超管，返回带 Bearer token 的 headers。"""
    user = user_factory()
    db_session.add(user)
    await db_session.commit()
    resp = await client.post(
        "/api/v1/auth/login",
        data={"username": user.username, "password": "Testing123!"},
    )
    assert resp.status_code == 200
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def test_create_book_success(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    resp = await client.post(
        "/api/v1/books",
        json={"title": "FastAPI 实战", "author": "作者甲", "isbn": "9780000000001"},
        headers=auth_headers,
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["title"] == "FastAPI 实战"
    assert body["id"] > 0


async def test_duplicate_isbn_returns_409(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    for _ in range(2):
        resp = await client.post(
            "/api/v1/books",
            json={"title": "Book", "author": "A", "isbn": "9780000000002"},
            headers=auth_headers,
        )
    assert resp.status_code == 409


async def test_list_with_keyword(client: AsyncClient, auth_headers: dict[str, str]) -> None:
    for title in ["Python 入门", "Go 进阶", "Python 高级"]:
        await client.post(
            "/api/v1/books",
            json={"title": title, "author": "A"},
            headers=auth_headers,
        )
    resp = await client.get("/api/v1/books?keyword=Python", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["total"] == 2
```

运行：
```bash
make test-quick
# 或单个文件：
uv run pytest tests/integration/test_books.py -v
```

### Step 8：质量门

```bash
make check       # lint + type + test 一把梭
```

全绿后 commit。

### 新增模块交付清单（Checklist）

```
☐ src/app/models/<x>.py              （继承 AuditedModel，字段中文 description）
☐ src/app/models/__init__.py         （import 新模型）
☐ src/app/schemas/<x>.py             （Create / Update / Out）
☐ src/app/repositories/<x>.py        （分页 / 软删过滤）
☐ src/app/services/<x>.py            （异常定义 + 审计 log_change）
☐ src/app/api/v1/endpoints/<x>.py    （JSON API）
☐ src/app/api/v1/__init__.py         （include_router）
☐ src/app/portals/admin/views/<x>.py （SSR CRUD）
☐ src/app/portals/admin/__init__.py  （include_router）
☐ templates/admin/<x>/list.html
☐ templates/admin/<x>/form.html
☐ scripts/seed.py                    （菜单 + 角色权限）
☐ templates/admin/_layout.html       （侧边栏入口）
☐ tests/integration/test_<x>.py      （≥ 3 个典型用例）
☐ Alembic 迁移文件                   （upgrade + downgrade）
☐ make check                         （全绿）
```

---

## 权限与菜单接入

### Casbin 模型

位置：[src/app/rbac/model.conf](../src/app/rbac/model.conf)

语义：
- `p` 是 policy：`(subject, object, action)` = 角色 / 用户 id，模块 code，`allow`
- `g` 是 grouping：`(user_id, role_code)` = 某用户属于某角色
- `e` 是 effect：`some(where (p_eft == allow))` = 只要有一条 allow 就放行
- `m` 是 matcher：subject 属于某角色 AND object 匹配 AND action 匹配

### 权限 code 命名规范

```
<domain>:<resource>[:<action>]

示例：
  system:user        - 用户管理页整体（默认包含 list/create/edit/delete）
  system:role        - 角色管理
  system:book        - 新加的图书管理（本 walkthrough）
  system:audit       - 审计日志
  member             - （特殊）顶级目录，无权限动作
```

**Rule**：`admin_require_perm("system:book")` 里的 code 必须和 [scripts/seed.py](../scripts/seed.py) 里菜单 `code` 一一对应。

### 新增权限的流程

1. **定义菜单**：在 seed.py 的 `_MENU_BLUEPRINT` 加一条 `{"code": "system:book", ...}`
2. **绑到角色**：在 `_ROLE_BLUEPRINT` 的 `menus` 列表加 `"system:book"`
3. **路由门禁**：`router = APIRouter(dependencies=[Depends(admin_require_perm("system:book"))])`
4. **重 seed**：`make seed`（幂等）
5. **重建 Casbin 策略**：seed 末尾自动跑 `rebuild_policies_from_db`

### 超管

`superadmin` 角色走 Casbin 通配策略 `p, superadmin, *, *`。不需要在每个模块里单独授权。

### 动态授权

通过后台"角色管理"页给任意角色勾选任意菜单。保存后会触发 Redis pub/sub `casbin:reload` 事件，所有 app 实例热重载。

---

## 前端（HTMX + Alpine + Jinja）

### 三个库分工

| 库 | 职责 | 示例 |
|---|---|---|
| **HTMX** | 局部刷新（ajax 式）+ 服务端返回 HTML 片段 | 搜索、删除、分页 |
| **Alpine.js** | 轻前端状态（弹窗、切换、计数器、SSE）| 批量选择、验证码倒计时 |
| **Jinja2** | 服务端模板渲染 | 整页 + HTMX 片段 |

### HTMX 常用属性

```html
<form hx-get="/admin/users" hx-target="#users-table-wrapper" hx-swap="outerHTML" hx-push-url="true">
    <input name="keyword">
    <button type="submit">搜索</button>
</form>
```
- `hx-get` / `hx-post` / `hx-delete`：发请求，而不是走默认表单
- `hx-target`：替换哪个 DOM 元素
- `hx-swap`：替换方式（`outerHTML` / `innerHTML` / `beforeend` ...）
- `hx-push-url="true"`：URL 同步，支持浏览器后退

### HTMX 检测

```python
def _is_htmx(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"

# view 函数里：
template = "admin/users/_table.html" if _is_htmx(request) else "admin/users/list.html"
```
HTMX 请求返回部分模板（`_table.html`），否则返回整页（`list.html`）。

### Alpine.js 组件注册

**Rule**：所有 Alpine 组件必须注册在 [static/js/admin-components.js](../static/js/admin-components.js) 的 `alpine:init` 监听器里：

```js
document.addEventListener("alpine:init", () => {
    Alpine.data("myComponent", () => ({
        count: 0,
        inc() { this.count++; },
    }));
});
```

**Rule**：`admin-components.js` 必须在 `alpine.min.js` **之前**加载（见 [templates/_shared/base.html](../templates/_shared/base.html)）。否则 `alpine:init` 事件已触发，组件注册不上。

**Rule**：涉及表达式（`x-data` / `x-init` / `x-show` / `@click` 等）必须在 CSP 里放开 `'unsafe-eval'`（Alpine 标准构建用 `new Function()`）。见 [src/app/middleware/security_headers.py](../src/app/middleware/security_headers.py)。

### Jinja2 模板作用域

```
templates/
├── _shared/            # 两个 portal 共用（base.html / _macros.html / _toast.html / emails/）
├── admin/              # 后台 SSR
└── client/             # C 端 SSR
```

**Rule**：每个 portal 有独立的 `Jinja2Templates` 实例（`portals/admin/templates.py` vs `portals/client/templates.py`）和各自的 `context_processor`。admin 只注入 `csrf_token + current_flash`；client 多注入 `t / current_lang / current_theme`。

### 模板继承

```
_shared/base.html         ← 最外层（html/head/body）
  └─ admin/_layout.html   ← 后台布局（侧边栏 + 顶栏）
     └─ admin/users/list.html ← 业务页
```

业务页只写 `{% block content %}` 和 `{% block page_title %}`，其他全部继承。

---

## 模板 Macro 速查

位置：[templates/_shared/_macros.html](../templates/_shared/_macros.html)

| Macro | 签名 | 用途 |
|---|---|---|
| `csrf_field(token)` | 输出 `<input hidden>` | 旧模板手写，现代模板直接写 `<input ... csrf_token>` |
| `status_badge(value, labels, active_key="ACTIVE", warn_key=None)` | 枚举值 → 三色 pill | 用户/会员/订单状态 |
| `pagination(page, total_pages, base, qs="")` | 分页上下页 | 列表页底部 |
| `delete_form(action, csrf_token, confirm, label)` | 行内删除按钮 | 表格行的"删除"列 |
| `form_field(name, label, value, type, required, maxlength, ...)` | 普通输入字段 | 大多数表单项 |
| `form_textarea(name, label, value, rows, ...)` | 多行输入 | 描述 / 备注 |
| `empty_row(colspan, text="暂无数据")` | 空态 `<tr>` | 表格空态 |
| `error_banner(message)` | 红色错误横幅 | 表单顶部 |
| `success_banner(message)` | 绿色成功横幅 | 表单顶部 |
| `markdown_editor(name, label, value, rows, ...)` | 带实时预览的 Markdown 编辑器 | 公告 / 富文本内容 |
| `date_range(name_from, name_to, value_from, value_to, label)` | 日期范围过滤 | 高级搜索 |
| `multi_select(name, label, options, selected, placeholder)` | 多选下拉 | 高级搜索 |

**用法**：
```jinja2
{% from "_shared/_macros.html" import form_field, pagination %}
{{ form_field("title", "书名", required=True) }}
```

---

## 测试编写

### 三类测试

| 类型 | 位置 | 特点 |
|---|---|---|
| **unit** | [tests/unit/](../tests/unit/) | 不碰 DB / Redis，纯逻辑，快 |
| **integration** | [tests/integration/](../tests/integration/) | 真实 PG + Redis（docker service），走 ASGI transport |
| **factory** | [tests/factories.py](../tests/factories.py) | 构造测试数据（Polyfactory + 手写） |

### fixture（[tests/conftest.py](../tests/conftest.py)）

| Fixture | 类型 | 说明 |
|---|---|---|
| `client` | `AsyncClient` | 直连 ASGI（不走网络），自动附 CSRF |
| `db_session` | `AsyncSession` | 测试结束清空业务表 |
| `_flush_redis_between_tests` | autouse | 每个测试前清 Redis 限流计数 |

### 编写规范

```python
async def test_<action>_<expected>(
    client: AsyncClient,
    db_session: AsyncSession,  # 需要 DB 时加
) -> None:
    """中文一句话描述测试意图。"""
    # Arrange：造数据
    # Act：调 API
    resp = await client.post(...)
    # Assert：断言
    assert resp.status_code == 201
    assert resp.json()["id"] > 0
```

### 运行

```bash
make test          # 全量（含 coverage）
make test-quick    # 快速（无 coverage）
uv run pytest tests/integration/test_books.py -v          # 单文件
uv run pytest tests/integration/test_books.py::test_x -v  # 单测试
```

### 覆盖率阈值

CI 强制 **≥ 60%**。`pyproject.toml` 的 `[tool.coverage.report] fail_under = 60`。本地 `make test` 不卡阈值便于 WIP。

---

## Alembic 迁移

### 生成迁移

```bash
make db-revision MSG="add books table"
# 产物：alembic/versions/YYYYMMDD_HHMM_<hash>_add_books_table.py
```

**Rule**：生成后**必须打开文件检查**：
- `upgrade()` 里的 SQL 是否符合预期
- `downgrade()` 能正常回退
- PostgreSQL Enum 类型：`downgrade()` 里记得 `op.execute("DROP TYPE IF EXISTS <name>")`

### 应用迁移

```bash
make db-migrate           # 升到 head
uv run alembic current    # 看当前版本
uv run alembic history    # 所有版本
```

### 回退

```bash
make db-downgrade         # 回退一步
uv run alembic downgrade <revision>  # 回到指定
```

### 常见坑

1. **autogenerate 看不到新 model**：忘了在 [src/app/models/__init__.py](../src/app/models/__init__.py) import
2. **column comment 丢失**：SQLModel `Field(description=...)` 默认不写 DB comment；autogenerate 一般不生成 comment。如要生成，改 `Field(sa_column=Column(..., comment="..."))`。
3. **多头冲突**：多人并行分支各自生成迁移 → 合并时 `alembic heads` 看到多个头。用 `alembic merge` 合并。

---

## 异步任务（Taskiq）

位置：[src/app/tasks/](../src/app/tasks/)

### 注册任务

```python
# src/app/tasks/book_tasks.py
from app.tasks.broker import broker


@broker.task(task_name="book.reindex", retry_on_error=True, max_retries=3)
async def reindex_book(book_id: int) -> None:
    """某本书改动后触发搜索索引重建。"""
    # 实现...
```

**Rule**：所有 `@broker.task` 必须在 [src/app/tasks/__init__.py](../src/app/tasks/__init__.py) 被 import（否则 worker 扫不到）：
```python
from app.tasks.book_tasks import reindex_book
__all__ = [..., "reindex_book"]
```

### 入队

```python
# 业务代码里
from app.tasks.book_tasks import reindex_book

await reindex_book.kiq(book_id=42)
```

### 本地调试

- **测试**：`broker` 在 `pytest` 进程里自动变成 `InMemoryBroker`，`kiq` = 立即同步执行
- **开发**：`make worker` 另起一个进程消费 Redis 队列
- **生产**：docker-compose.prod.yml 自动起 `admin_worker` service

---

## 定时任务（Scheduler）

位置：[src/app/tasks/scheduler.py](../src/app/tasks/scheduler.py) + [src/app/tasks/cleanup.py](../src/app/tasks/cleanup.py)

### 写一个 cron

```python
# src/app/tasks/cleanup.py
from app.tasks.broker import broker

@broker.task(
    task_name="cleanup.my_task",
    schedule=[{"cron": "0 3 * * *"}],   # 每天 03:00 UTC
)
async def my_task() -> None:
    """每天 03:00 跑一次。"""
    ...
```

**Rule**：定时任务的注册（`import`）必须在 [src/app/tasks/__init__.py](../src/app/tasks/__init__.py) 体现，否则 scheduler 扫不到。

### 启动

- **本地**：`make scheduler`（一个独立进程，按 cron 入队任务；真正执行仍靠 `make worker`）
- **生产**：docker-compose.prod.yml 有 `admin_scheduler` service

### 注意时区

cron 默认按 worker 所在时区。容器里一般是 UTC。要改 Asia/Shanghai 的话，Dockerfile 里设 `ENV TZ=Asia/Shanghai`。

---

## 通知系统

位置：[src/app/services/notifications/](../src/app/services/notifications/)

### 架构

```
业务代码
  └─ send_notification.kiq("channel_code", payload_dict)   ← Taskiq 任务
     └─ dispatcher.send(session, code, payload)
        ├─ 查通道（DB + Redis 60s 缓存）
        ├─ 校验 Feature Flag notify.<type>
        ├─ 校验通道 enabled + config 完整
        └─ 分派到 backends/<type>.py
           ├─ email_smtp.py     (aiosmtplib)
           ├─ email_resend.py   (httpx → Resend API)
           ├─ telegram.py       (httpx → Bot API)
           ├─ whatsapp.py       (httpx → Meta Cloud API)
           └─ webhook.py        (httpx → 任意 URL)
```

### 发一条通知

```python
from app.services.notifications.base import NotificationPayload
from app.tasks.notify import send_notification

payload = NotificationPayload(
    subject="测试",
    body_text="你好",
    body_html="<p>你好</p>",
    to="user@example.com",  # email / whatsapp 必填；telegram / webhook 看 config
)
await send_notification.kiq(channel_code="primary_email_resend", payload_dict=payload.to_dict())
```

### 通道配置流程

1. 后台 `/admin/notification-channels` → 编辑目标通道
2. 填 `config` JSON（每类 schema 不同，见 [src/app/services/notifications/backends/](../src/app/services/notifications/backends/) 各文件头 docstring）
3. 启用通道
4. 点"测试"按钮 → 弹窗填收件地址 → 确认收到

### 关闭整类通知（合规场景）

不用删通道，关 Feature Flag：
```
/admin/feature-flags → notify.email_smtp / notify.email_resend → 关闭
```
dispatcher 会拒绝派发，通道保留不动。

---

## 站内信（SSE）

位置：[src/app/services/messages.py](../src/app/services/messages.py) + [src/app/portals/client/views/messages.py](../src/app/portals/client/views/messages.py)

### 发一条站内信

```python
from app.services import messages
from app.models.message import MessageLevel

# 定向给某会员
await messages.send_to_member(
    session,
    recipient_id=42,
    title="订单已发货",
    body="您的订单 #123 已发货，预计 3 天内送达。",
    level=MessageLevel.SUCCESS,
    link_url="/orders/123",
    operator_id=admin_user.id,
)
await session.commit()

# 广播给所有会员
await messages.send_broadcast(
    session,
    title="系统维护公告",
    body="今晚 22:00-23:00 维护",
    level=MessageLevel.WARNING,
)
await session.commit()
```

发完会自动走 Redis pub/sub 推给在线会员（`im:member:{id}` 或 `im:broadcast` 频道）。

### C 端接收

C 端布局 [templates/client/_layout.html](../templates/client/_layout.html) 里有 `<a href="/messages" x-data="inboxBadge()">`，Alpine 组件 `inboxBadge`（见 [static/js/admin-components.js](../static/js/admin-components.js)）会：
1. 启动时 `GET /api/messages/unread` 拿未读数
2. `new EventSource("/messages/stream")` 长连接
3. 收到 SSE 事件 → 计数 +1，弹 toast

### 注意

- SSE 长连接**计数 worker 进程数**。并发会员数 × 每会员 1 连接。单机 uvicorn 默认 1 worker 顶不住几千会员——生产用 gunicorn 多 worker 或上层再套 nginx。
- Redis pub/sub 是 **fire-and-forget**，会员离线时发的消息不会堆积在连接上。但**消息本身入库了**，下次登录看列表能看到。

---

## 系统事件 Hook

位置：[src/app/services/system_notify.py](../src/app/services/system_notify.py)

### 用法

```python
from app.services import system_notify

await system_notify.notify_event(
    "admin.sensitive_action",
    f"管理员 {current.username} 做了某敏感操作",
    extra={"user_id": current.id, "target": "whatever"},
)
```

### 配置

环境变量 `SYSTEM_NOTIFY_CHANNELS="ops_telegram,alerts_webhook"`（逗号分隔通道 code）。
- 未配置 → 空转，不发
- 配置了 → 按列表广播；单通道失败不影响其他通道

### 现有 hook 点

| 事件 code | 触发处 |
|---|---|
| `admin.login.success` / `admin.login.failure` | [src/app/portals/admin/views/auth.py](../src/app/portals/admin/views/auth.py) |
| `admin.password_changed` | [src/app/portals/admin/views/account.py](../src/app/portals/admin/views/account.py) |
| `admin.role_assigned` | [src/app/portals/admin/views/users.py](../src/app/portals/admin/views/users.py) |
| `member.login.success` / `member.register` | [src/app/portals/client/views/auth.py](../src/app/portals/client/views/auth.py) |

新增 hook 点：在业务代码里直接调 `notify_event(...)` 即可。

---

## 限流 / 缓存

### 通用限流（[src/app/api/rate_limit.py](../src/app/api/rate_limit.py)）

```python
from app.api.rate_limit import rate_limit

@router.post(
    "/foo",
    dependencies=[Depends(rate_limit("foo_scope", limit=30, window_sec=60))],
)
async def foo(...): ...
```

- `scope`：Redis key 前缀，区分接口
- `limit` / `window_sec`：窗口内最大次数 / 窗口长度（秒）
- `by="ip"`（默认）或 `by="user"`（登录后按 user id，未登录回落 IP）

Redis 挂掉时**放行**（不把业务打死）。

### Redis 缓存约定

key 前缀表（避免冲突）：

| 前缀 | 用途 |
|---|---|
| `rl:<scope>:<identity>` | rate_limit 计数 |
| `verify:<purpose>:code:<addr>` | 验证码 |
| `verify:<purpose>:cd:<addr>` | 验证码冷却锁 |
| `verify:<purpose>:tries:<addr>` | 验证码错误次数 |
| `auth:lock:<type>:<identifier>` | 账号锁定 |
| `featflag:<code>` | Feature Flag 缓存 |
| `notif:channel:<code>` | 通知通道缓存 |
| `im:member:<id>` | 站内信 pub/sub |
| `im:broadcast` | 站内信广播 |
| `casbin:reload` | RBAC 热重载 |
| `jwt:revoked:<jti>` | Token 黑名单 |

**Rule**：新加的缓存必须定一个唯一前缀，避免和上表冲突。

---

## 审计日志

位置：[src/app/services/audit.py](../src/app/services/audit.py) + [src/app/services/audit_diff.py](../src/app/services/audit_diff.py)

### 写一条审计（与业务事务同生共死）

```python
from app.services.audit_diff import log_change, snapshot

before = snapshot(user)
user.status = UserStatus.DISABLED
session.add(user)
await session.flush()

await log_change(
    session,
    action="user.disable",
    target_type="user",
    target_id=user.id,
    before=before,
    after=snapshot(user),
    actor_user_id=operator_id,
)
```

### 独立写审计（用于登录失败等要独立 commit 的场景）

```python
from app.services import audit as audit_service

await audit_service.log_independent(
    "login.failure",
    actor_username=username,
    ip=client_ip,
    user_agent=user_agent,
    detail="password mismatch",
)
```

### 动作 code 命名

```
<domain>.<verb>[.<adverb>]

示例：
  user.create           - 创建用户
  user.update           - 更新
  user.delete           - 软删
  user.bulk_delete      - 批量软删
  user.bulk_set_status  - 批量改状态
  login.success         - 登录成功
  login.failure         - 登录失败
  role.assign           - 授权
  password.change       - 改密
  feature_flag.toggle   - 翻 FF 开关
```

**Rule**：规范一致性比短小更重要，遵守 `domain.verb` 格式。

---

## 国际化 (i18n)

位置：[src/app/core/i18n.py](../src/app/core/i18n.py) + [locales/zh.json](../locales/zh.json) / [locales/en.json](../locales/en.json)

### 加新语言串

1. 同时在 `locales/zh.json` + `locales/en.json` 加相同 key
2. 模板里 `{{ t('section.key') }}` 调用
3. 若缺某语言，会回退到另一种

### 仅 C 端用

admin 后台目前是中文硬编码。如要做后台 i18n，需要 admin 模板也接入 `t()`。

---

## CSRF / 表单

位置：[src/app/middleware/csrf.py](../src/app/middleware/csrf.py)

### 规则

1. SSR 的 **POST/PUT/DELETE** 默认被挡，除非路径在豁免表
2. 有效 token 来自两处：
   - urlencoded body 里 `csrf_token=<value>`
   - 请求头 `X-CSRF-Token: <value>`
3. **multipart/form-data 不会解析 body** → 必须走 header

### SSR 表单模板

```html
<form method="post" action="/admin/xxx">
    <input type="hidden" name="csrf_token" value="{{ csrf_token }}">
    ...
</form>
```

### Ajax / fetch

```js
const body = new URLSearchParams({ email, csrf_token: "{{ csrf_token }}" });
await fetch("/xxx", {
    method: "POST",
    body: body,
    credentials: "same-origin",
    headers: {
        "Content-Type": "application/x-www-form-urlencoded",
        "X-CSRF-Token": "{{ csrf_token }}",
    },
});
```

### 测试

`_CSRFAwareClient`（见 [tests/conftest.py](../tests/conftest.py)）自动附 `X-CSRF-Token` header，测试代码无感知。

---

## 文件上传

位置：[src/app/services/upload.py](../src/app/services/upload.py)

### 用法

```python
from app.services.upload import save_upload

result = await save_upload(file, category="avatar")
# result.url        → 公开访问 URL（相对路径）
# result.thumb_url  → 缩略图 URL（仅 avatar 类生成）
```

- `category` 决定子目录 + 是否生成缩略图
- 图片自动 EXIF 矫正 + 压缩（Pillow）
- MIME 白名单 + 大小上限 5MB（见 `settings.upload_max_mb`）

### 后端切换

- `UPLOAD_BACKEND=local`：文件存本地磁盘 `settings.upload_dir`，经 StaticFiles mount 暴露
- `UPLOAD_BACKEND=s3`：存 S3 / MinIO / R2 / OSS 任意兼容实现，配 `S3_ENDPOINT_URL` / `S3_BUCKET` / `S3_ACCESS_KEY` / `S3_SECRET_KEY`

---

## 质量门 & 本地调试

### 本地质量门（等同 CI）

```bash
make check       # lint + type + test 一把梭
```

拆开跑：
```bash
make lint        # ruff check
make fmt         # ruff format
make type        # mypy
make test        # pytest 带 coverage
make test-quick  # pytest 无 coverage，快
```

### pre-commit

```bash
make install     # 会自动装 pre-commit hook
```
从此 `git commit` 前自动跑 ruff / mypy / pytest。

### 依赖审计

```bash
make audit       # pip-audit 扫 CVE
```

---

## 常见陷阱（Pitfalls）

### 1. 新 model 忘了在 `models/__init__.py` import
→ Alembic autogenerate 发现不到，迁移里空的。

### 2. 新 Alpine 组件没注册就用
→ 报 `xxx is not defined`。必须在 [static/js/admin-components.js](../static/js/admin-components.js) 的 `alpine:init` 里注册。

### 3. 脚本加载顺序错
→ `alpine.min.js` 必须在 `admin-components.js` **之后**加载（后者注册 `alpine:init` 监听器，前者触发事件）。见 [templates/_shared/base.html](../templates/_shared/base.html)。

### 4. 表单用 FormData 发送，CSRF 报错
→ `FormData` 是 multipart，中间件不解析 body。改用 `URLSearchParams` + `Content-Type: application/x-www-form-urlencoded` + `X-CSRF-Token` header。

### 5. JSON 入参在 `x-data` 里用双引号
→ `tojson` 产出含 `"`，和外层属性双引号冲突。改用外层**单引号** `x-data='...'`。

### 6. Service 里 commit 了
→ View / endpoint 重复 commit 或拿不到完整结果。**一律不 commit**，让调用方决定。

### 7. Service 抛 HTTPException
→ 业务层和 HTTP 绑死，API 和 portal 无法复用。改抛自定义业务异常。

### 8. 忘了更新 Casbin
→ 改了角色/菜单关系但没重建，前端看得到菜单点不进去。手动 `redis-cli PUBLISH casbin:reload 1` 或重跑 seed。

### 9. Alembic downgrade 挂 Enum
→ PostgreSQL Enum 需要 `op.execute("DROP TYPE IF EXISTS <name>")`，否则第二次 upgrade 时报 "type already exists"。

### 10. 容器构建用 admin:latest，生产没拉新镜像
→ 忘了 `docker compose pull`。用 `scripts/deploy.sh` 会自动 pull。

### 11. 审计动作 code 不规范
→ 查 audit_logs 时过滤混乱。严格按 `domain.verb` 格式。

### 12. C 端视图依赖 admin deps
→ 跨 portal 依赖污染。两个 portal 完全独立；业务层才共享。

---

## 快速参考：关键文件地图

| 目的 | 文件 |
|---|---|
| 全局配置 | [src/app/core/config.py](../src/app/core/config.py) |
| DB 连接 | [src/app/core/db.py](../src/app/core/db.py) |
| Redis 连接 | [src/app/core/redis.py](../src/app/core/redis.py) |
| 日志 | [src/app/core/logging.py](../src/app/core/logging.py) |
| JWT / 密码 | [src/app/core/security/](../src/app/core/security/) |
| 模型基类 | [src/app/models/base.py](../src/app/models/base.py) |
| CSRF 中间件 | [src/app/middleware/csrf.py](../src/app/middleware/csrf.py) |
| 访问日志中间件 | [src/app/middleware/access_log.py](../src/app/middleware/access_log.py) |
| 安全头中间件 | [src/app/middleware/security_headers.py](../src/app/middleware/security_headers.py) |
| RBAC 强制器 | [src/app/rbac/enforcer.py](../src/app/rbac/enforcer.py) |
| Casbin 模型 | [src/app/rbac/model.conf](../src/app/rbac/model.conf) |
| Admin 主入口 | [src/app/portals/admin/__init__.py](../src/app/portals/admin/__init__.py) |
| Admin 布局模板 | [templates/admin/_layout.html](../templates/admin/_layout.html) |
| C 端主入口 | [src/app/portals/client/__init__.py](../src/app/portals/client/__init__.py) |
| C 端布局模板 | [templates/client/_layout.html](../templates/client/_layout.html) |
| API v1 主入口 | [src/app/api/v1/__init__.py](../src/app/api/v1/__init__.py) |
| 全局依赖 | [src/app/api/deps.py](../src/app/api/deps.py) |
| Taskiq broker | [src/app/tasks/broker.py](../src/app/tasks/broker.py) |
| Scheduler | [src/app/tasks/scheduler.py](../src/app/tasks/scheduler.py) |
| 通知调度 | [src/app/services/notifications/dispatcher.py](../src/app/services/notifications/dispatcher.py) |
| 种子数据 | [scripts/seed.py](../scripts/seed.py) |
| 演示数据 | [scripts/seed_demo.py](../scripts/seed_demo.py) |
| 一键部署 | [scripts/deploy.sh](../scripts/deploy.sh) |

---

## 相关文档

- [架构说明](./architecture.md) — 请求生命周期 / 各模块协作
- [部署指南](./deployment.md) — 服务器前置 / 发版 / 回滚
- [运维手册](./runbook.md) — 应急场景速查
- [项目 README](../README.md) — 总览
