"""C 端首页。

匿名 + 登录两种视图共用同一模板，通过 current_member 是否为 None 判断。
"""

from fastapi import APIRouter, Request
from starlette.responses import Response

from app.portals.client.deps import OptionalMember
from app.portals.client.templates import templates

router = APIRouter()


@router.get("/", name="client.index")
async def index(request: Request, current: OptionalMember) -> Response:
    """首页：匿名访客看 CTA 注册/登录；登录后看欢迎语 + 会员中心入口。"""
    return templates.TemplateResponse(
        request,
        "client/index.html",
        {"current_member": current},
    )
