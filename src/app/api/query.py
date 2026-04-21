"""列表页查询参数工具：把空字符串规范化为 None。

背景：SSR 搜索表单的 `<select>` 默认选项 `value=""` 会在不选择时提交
`?status_filter=` 空串；Pydantic v2 不会把空串隐式转成 None，于是
`int | None` / `IntEnum | None` 参数一律 422。解决办法：用 BeforeValidator
把空串先转成 None 再交给下游类型。

用法：
    from typing import Annotated
    from app.api.query import OptionalInt, OptionalStr, BlankToNone
    from app.models.user import UserStatus

    OptionalUserStatus = Annotated[UserStatus | None, BlankToNone]

    @router.get("")
    async def list_users(
        status_filter: OptionalUserStatus = None,
        dept_id_filter: OptionalInt = None,
        keyword: OptionalStr = None,
    ): ...
"""

from typing import Annotated

from pydantic import BeforeValidator


def _blank_to_none(value: object) -> object:
    """空字符串或全空白字符串 → None；其他原样透传给后续类型解析。"""
    if isinstance(value, str) and value.strip() == "":
        return None
    return value


# 各 view 文件通过 `Annotated[SomeEnum | None, BlankToNone]` 拼出自己的别名
BlankToNone = BeforeValidator(_blank_to_none)

# 最常用的两个基础别名直接给出
OptionalInt = Annotated[int | None, BlankToNone]
OptionalStr = Annotated[str | None, BlankToNone]
