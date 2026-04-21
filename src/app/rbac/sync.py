"""把 user_roles + role_menus 同步到 casbin_rule。

策略转换规则：
- 每条 UserRole(user_id, role_id) → `g(user_id, role.code)`；
- 每条 RoleMenu(role_id, menu_id) → `p(role.code, menu.code, "allow")`；
- 角色 code == 'superadmin' 自动获得 `p(superadmin, *, *)` 通配；
- 被软删的 role / menu 不参与生成，保证历史数据不污染运行时。

调用时机：
- 应用启动（如果 casbin_rule 为空，先灌一次）；
- 业务层增删改 user_roles / role_menus 后；
- 管理员手动点"重建权限缓存"。
"""

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from app.models.menu import Menu
from app.models.role import Role
from app.models.role_menu import RoleMenu
from app.models.user_role import UserRole
from app.rbac.enforcer import get_enforcer, publish_reload

SUPERADMIN_ROLE_CODE = "superadmin"


async def rebuild_policies_from_db(session: AsyncSession) -> None:
    """清空 casbin_rule 后重新灌入；原子性由调用方事务保障。"""
    enforcer = await get_enforcer()

    # 清空旧策略（clear_policy 是 sync 内存操作，save_policy 是 async DB 写入）
    enforcer.clear_policy()
    await enforcer.save_policy()

    # 查出所有角色（未软删）以获取 id → code 映射
    roles_result = await session.execute(select(Role).where(col(Role.deleted_at).is_(None)))
    id_to_role_code: dict[int, str] = {}
    for role in roles_result.scalars():
        assert role.id is not None
        id_to_role_code[role.id] = role.code

    # 查出所有菜单（未软删）以获取 id → code 映射
    menus_result = await session.execute(select(Menu).where(col(Menu.deleted_at).is_(None)))
    id_to_menu_code: dict[int, str] = {}
    for menu in menus_result.scalars():
        assert menu.id is not None
        id_to_menu_code[menu.id] = menu.code

    # 生成 p 策略：role_code → menu_code, allow
    role_menu_rows = (await session.execute(select(RoleMenu))).scalars().all()
    for rm in role_menu_rows:
        role_code = id_to_role_code.get(rm.role_id)
        menu_code = id_to_menu_code.get(rm.menu_id)
        if role_code is None or menu_code is None:
            continue  # 关联了已软删资源，跳过
        await enforcer.add_policy(role_code, menu_code, "allow")

    # 生成 g 策略：user_id → role_code
    user_role_rows = (await session.execute(select(UserRole))).scalars().all()
    for ur in user_role_rows:
        role_code = id_to_role_code.get(ur.role_id)
        if role_code is None:
            continue
        await enforcer.add_grouping_policy(str(ur.user_id), role_code)

    # 超管通配：保证 superadmin 角色不依赖 role_menus 数据
    if SUPERADMIN_ROLE_CODE in id_to_role_code.values():
        await enforcer.add_policy(SUPERADMIN_ROLE_CODE, "*", "*")

    await enforcer.save_policy()

    # 广播"策略已变"，让其他进程（app 实例、worker）重载内存快照
    await publish_reload()
