"""初始化标准种子数据：账号 / 角色 / 菜单 / 组织 / 字典 / 配置 / 公告。

约定：
- **幂等**：按 code / key 去重，已存在就跳过，可反复运行；
- **全面**：覆盖后台演示所需的全部基础数据，让登录后首屏不是空的；
- **不造假数据**：只建结构性必需项；业务数据（用户列表等）留给管理员自建。

运行：
    docker compose up -d postgres redis
    uv run alembic upgrade head
    uv run python scripts/seed.py
"""

import asyncio
import sys
from pathlib import Path

# 使 src/ 布局下的 app 包可被导入（独立脚本，无需依赖 PYTHONPATH）
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from app.core.db import dispose_engine, get_session_factory
from app.core.security import hash_password
from app.models.config import Config
from app.models.dept import Dept
from app.models.dict_item import DictItem
from app.models.dict_type import DictType
from app.models.feature_flag import FeatureFlag
from app.models.level import Level
from app.models.member_level import MemberLevel
from app.models.menu import Menu, MenuType
from app.models.notice import Notice, NoticeStatus
from app.models.notification_channel import NotificationChannel, NotificationType
from app.models.position import Position
from app.models.role import Role
from app.models.role_menu import RoleMenu
from app.models.user import User, UserStatus
from app.models.user_role import UserRole
from app.rbac import dispose_enforcer, rebuild_policies_from_db

ADMIN_USERNAME = "admin"
ADMIN_INITIAL_PASSWORD = "admin123"  # noqa: S105 - 开发默认，上线前必须改
SUPERADMIN_ROLE_CODE = "superadmin"


# ---------- 菜单蓝图 ----------
# 每项字段：code / name / type / parent_code (None=顶级) / path / icon / sort_order
_MENU_BLUEPRINT: list[dict[str, str | int | None]] = [
    # 仪表盘
    {
        "code": "dashboard",
        "name": "仪表盘",
        "type": "MENU",
        "parent_code": None,
        "path": "/dashboard",
        "icon": "layout-dashboard",
        "sort_order": 10,
    },
    # 系统管理
    {
        "code": "system",
        "name": "系统管理",
        "type": "DIRECTORY",
        "parent_code": None,
        "path": None,
        "icon": "settings",
        "sort_order": 20,
    },
    {
        "code": "system:user",
        "name": "用户管理",
        "type": "MENU",
        "parent_code": "system",
        "path": "/system/user",
        "icon": "users",
        "sort_order": 21,
    },
    {
        "code": "system:role",
        "name": "角色管理",
        "type": "MENU",
        "parent_code": "system",
        "path": "/system/role",
        "icon": "shield",
        "sort_order": 22,
    },
    {
        "code": "system:menu",
        "name": "菜单管理",
        "type": "MENU",
        "parent_code": "system",
        "path": "/system/menu",
        "icon": "list-tree",
        "sort_order": 23,
    },
    # 组织架构
    {
        "code": "org",
        "name": "组织架构",
        "type": "DIRECTORY",
        "parent_code": None,
        "path": None,
        "icon": "building",
        "sort_order": 30,
    },
    {
        "code": "system:dept",
        "name": "部门管理",
        "type": "MENU",
        "parent_code": "org",
        "path": "/system/dept",
        "icon": "network",
        "sort_order": 31,
    },
    {
        "code": "system:position",
        "name": "岗位管理",
        "type": "MENU",
        "parent_code": "org",
        "path": "/system/position",
        "icon": "briefcase",
        "sort_order": 32,
    },
    {
        "code": "system:level",
        "name": "职级管理",
        "type": "MENU",
        "parent_code": "org",
        "path": "/system/level",
        "icon": "trophy",
        "sort_order": 33,
    },
    # 基础数据
    {
        "code": "basedata",
        "name": "基础数据",
        "type": "DIRECTORY",
        "parent_code": None,
        "path": None,
        "icon": "database",
        "sort_order": 40,
    },
    {
        "code": "system:dict",
        "name": "数据字典",
        "type": "MENU",
        "parent_code": "basedata",
        "path": "/system/dict",
        "icon": "book-a",
        "sort_order": 41,
    },
    {
        "code": "system:config",
        "name": "系统配置",
        "type": "MENU",
        "parent_code": "basedata",
        "path": "/system/config",
        "icon": "sliders",
        "sort_order": 42,
    },
    {
        "code": "system:feature_flag",
        "name": "Feature Flags",
        "type": "MENU",
        "parent_code": "basedata",
        "path": "/system/feature-flags",
        "icon": "toggle-right",
        "sort_order": 43,
    },
    {
        "code": "system:notify_channel",
        "name": "通知通道",
        "type": "MENU",
        "parent_code": "basedata",
        "path": "/system/notification-channels",
        "icon": "send",
        "sort_order": 44,
    },
    # 内容运营
    {
        "code": "content",
        "name": "内容运营",
        "type": "DIRECTORY",
        "parent_code": None,
        "path": None,
        "icon": "megaphone",
        "sort_order": 50,
    },
    {
        "code": "system:notice",
        "name": "公告管理",
        "type": "MENU",
        "parent_code": "content",
        "path": "/system/notice",
        "icon": "bell",
        "sort_order": 51,
    },
    {
        "code": "system:message",
        "name": "站内信",
        "type": "MENU",
        "parent_code": "content",
        "path": "/admin/messages",
        "icon": "mail",
        "sort_order": 52,
    },
    {
        "code": "system:audit",
        "name": "审计日志",
        "type": "MENU",
        "parent_code": "system",
        "path": "/admin/audit-logs",
        "icon": "scroll-text",
        "sort_order": 29,
    },
    # C 端会员
    {
        "code": "member",
        "name": "会员中心",
        "type": "DIRECTORY",
        "parent_code": None,
        "path": None,
        "icon": "user-round",
        "sort_order": 60,
    },
    {
        "code": "system:member",
        "name": "会员管理",
        "type": "MENU",
        "parent_code": "member",
        "path": "/system/member",
        "icon": "users-round",
        "sort_order": 61,
    },
    {
        "code": "system:member_level",
        "name": "会员等级",
        "type": "MENU",
        "parent_code": "member",
        "path": "/system/member-level",
        "icon": "medal",
        "sort_order": 62,
    },
]

# ---------- 角色蓝图 ----------
# superadmin 走通配，不在这里列。其他角色需要声明拥有的菜单 code。
_ROLE_BLUEPRINT: list[dict[str, object]] = [
    {
        "code": "admin",
        "name": "系统管理员",
        "description": "除菜单管理外的全部权限；日常后台管理角色",
        "menus": [
            "dashboard",
            "system",
            "system:user",
            "system:role",
            "system:audit",
            "org",
            "system:dept",
            "system:position",
            "system:level",
            "basedata",
            "system:dict",
            "system:config",
            "system:feature_flag",
            "system:notify_channel",
            "content",
            "system:notice",
            "system:message",
            "member",
            "system:member",
            "system:member_level",
        ],
    },
    {
        "code": "operator",
        "name": "内容运营",
        "description": "只允许访问公告与仪表盘",
        "menus": [
            "dashboard",
            "content",
            "system:notice",
            "system:message",
        ],
    },
    {
        "code": "viewer",
        "name": "只读访客",
        "description": "仅可查看仪表盘，用于演示与汇报场景",
        "menus": [
            "dashboard",
        ],
    },
]

# ---------- 部门蓝图 ----------
# 每项字段：code / name / parent_code (None=根) / sort_order
_DEPT_BLUEPRINT: list[dict[str, str | int | None]] = [
    {"code": "hq", "name": "总公司", "parent_code": None, "sort_order": 10},
    {"code": "tech", "name": "技术部", "parent_code": "hq", "sort_order": 20},
    {"code": "product", "name": "产品部", "parent_code": "hq", "sort_order": 30},
    {"code": "ops", "name": "运营部", "parent_code": "hq", "sort_order": 40},
    {"code": "hr", "name": "人力资源部", "parent_code": "hq", "sort_order": 50},
    {"code": "finance", "name": "财务部", "parent_code": "hq", "sort_order": 60},
]

# ---------- 岗位蓝图 ----------
_POSITION_BLUEPRINT: list[dict[str, str | int]] = [
    {"code": "ceo", "name": "首席执行官", "sort_order": 10},
    {"code": "cto", "name": "技术总监", "sort_order": 20},
    {"code": "manager", "name": "部门经理", "sort_order": 30},
    {"code": "tech_lead", "name": "技术主管", "sort_order": 40},
    {"code": "engineer", "name": "工程师", "sort_order": 50},
    {"code": "specialist", "name": "专员", "sort_order": 60},
    {"code": "intern", "name": "实习生", "sort_order": 70},
]

# ---------- 职级蓝图 ----------
_LEVEL_BLUEPRINT: list[dict[str, str | int]] = [
    {"code": f"P{n}", "name": f"P{n}", "sort_order": n * 10}
    for n in range(1, 10)  # P1-P9
]

# ---------- 字典蓝图 ----------
# type.code → {name, items: [{key, label, sort_order}, ...]}
_DICT_BLUEPRINT: list[dict[str, object]] = [
    {
        "code": "gender",
        "name": "性别",
        "description": "用户性别字典",
        "items": [
            {"key": "male", "label": "男", "sort_order": 10},
            {"key": "female", "label": "女", "sort_order": 20},
            {"key": "other", "label": "其他", "sort_order": 30},
        ],
    },
    {
        "code": "yes_no",
        "name": "是否",
        "description": "布尔选择字典",
        "items": [
            {"key": "yes", "label": "是", "sort_order": 10},
            {"key": "no", "label": "否", "sort_order": 20},
        ],
    },
    {
        "code": "user_status",
        "name": "用户状态",
        "description": "UserStatus 枚举对应字典",
        "items": [
            {"key": "active", "label": "启用", "sort_order": 10},
            {"key": "disabled", "label": "禁用", "sort_order": 20},
            {"key": "locked", "label": "锁定", "sort_order": 30},
        ],
    },
    {
        "code": "notice_status",
        "name": "公告状态",
        "description": "NoticeStatus 枚举对应字典",
        "items": [
            {"key": "draft", "label": "草稿", "sort_order": 10},
            {"key": "published", "label": "已发布", "sort_order": 20},
            {"key": "archived", "label": "归档", "sort_order": 30},
        ],
    },
]

# ---------- 配置蓝图 ----------
# 每项字段：key / name / value / group_name / description / sort_order
_CONFIG_BLUEPRINT: list[dict[str, str | int]] = [
    {
        "key": "site.name",
        "name": "站点名称",
        "value": "Admin 后台管理系统",
        "group_name": "site",
        "description": "显示在页头、浏览器标题上的名称",
        "sort_order": 10,
    },
    {
        "key": "site.logo_url",
        "name": "站点 Logo",
        "value": "/static/assets/logo.png",
        "group_name": "site",
        "description": "站点左上角 Logo 图片 URL",
        "sort_order": 20,
    },
    {
        "key": "site.copyright",
        "name": "版权声明",
        "value": "© 2026 Admin Panel. All rights reserved.",
        "group_name": "site",
        "description": "页脚版权信息",
        "sort_order": 30,
    },
    {
        "key": "site.icp",
        "name": "备案号",
        "value": "",
        "group_name": "site",
        "description": "工信部 ICP 备案号；国内部署需配置",
        "sort_order": 40,
    },
    {
        "key": "upload.max_mb",
        "name": "上传文件最大体积 (MB)",
        "value": "10",
        "group_name": "upload",
        "description": "单文件上传上限；超过则拒绝",
        "sort_order": 10,
    },
    {
        "key": "upload.allowed_image_types",
        "name": "允许的图片类型",
        "value": "jpg,jpeg,png,gif,webp",
        "group_name": "upload",
        "description": "头像 / 封面允许的扩展名，逗号分隔",
        "sort_order": 20,
    },
    {
        "key": "security.password_min_length",
        "name": "密码最小长度",
        "value": "8",
        "group_name": "security",
        "description": "用户改密时强制的最小长度",
        "sort_order": 10,
    },
    {
        "key": "security.login_fail_limit",
        "name": "登录失败锁定阈值",
        "value": "5",
        "group_name": "security",
        "description": "连续失败多少次后锁定账号（0 表示不锁）",
        "sort_order": 20,
    },
    {
        "key": "mail.smtp_host",
        "name": "SMTP 服务器",
        "value": "",
        "group_name": "mail",
        "description": "邮件发送服务器地址；留空则不发邮件",
        "sort_order": 10,
    },
    {
        "key": "mail.smtp_port",
        "name": "SMTP 端口",
        "value": "465",
        "group_name": "mail",
        "description": "SMTP 端口号；SSL 通常 465，STARTTLS 通常 587",
        "sort_order": 20,
    },
    {
        "key": "mail.from_address",
        "name": "发件人邮箱",
        "value": "",
        "group_name": "mail",
        "description": "系统邮件的 From 地址",
        "sort_order": 30,
    },
    {
        "key": "mail.from_name",
        "name": "发件人名称",
        "value": "Admin 系统",
        "group_name": "mail",
        "description": "收件人看到的发件人显示名",
        "sort_order": 40,
    },
]

# ---------- 会员等级蓝图 ----------
# C 端会员的消费等级；code 按升序，discount_rate=千分位
_MEMBER_LEVEL_BLUEPRINT: list[dict[str, str | int]] = [
    {
        "code": "v1",
        "name": "普通会员",
        "description": "注册即享",
        "min_points": 0,
        "discount_rate": 1000,
        "sort_order": 10,
    },
    {
        "code": "silver",
        "name": "银卡会员",
        "description": "累计消费满 1000 积分",
        "min_points": 1000,
        "discount_rate": 950,
        "sort_order": 20,
    },
    {
        "code": "gold",
        "name": "金卡会员",
        "description": "累计消费满 5000 积分",
        "min_points": 5000,
        "discount_rate": 900,
        "sort_order": 30,
    },
    {
        "code": "platinum",
        "name": "铂金会员",
        "description": "累计消费满 20000 积分",
        "min_points": 20000,
        "discount_rate": 850,
        "sort_order": 40,
    },
    {
        "code": "diamond",
        "name": "钻石会员",
        "description": "累计消费满 50000 积分",
        "min_points": 50000,
        "discount_rate": 800,
        "sort_order": 50,
    },
]


# ---------- Feature Flag 蓝图 ----------
# 默认全关；运营按需开启。code 命名约定：`<domain>.<feature>`
_FEATURE_FLAG_BLUEPRINT: list[dict[str, str | int | bool]] = [
    {
        "code": "auth.oauth_wechat",
        "name": "微信 OAuth 登录",
        "description": "启用后 C 端登录页展示'微信扫码登录'入口",
        "enabled": False,
        "rollout_percent": 100,
    },
    {
        "code": "auth.oauth_github",
        "name": "GitHub OAuth 登录",
        "description": "启用后 C 端登录页展示'用 GitHub 登录'入口",
        "enabled": False,
        "rollout_percent": 100,
    },
    {
        "code": "member.signup",
        "name": "会员注册入口",
        "description": "关闭则 /register 返 404（临时停止新用户注册用）",
        "enabled": True,
        "rollout_percent": 100,
    },
    {
        "code": "notify.email_smtp",
        "name": "SMTP 邮件通道",
        "description": "关闭后所有 SMTP 通道停发（合规 / 故障止损用）",
        "enabled": True,
        "rollout_percent": 100,
    },
    {
        "code": "notify.email_resend",
        "name": "Resend 邮件通道",
        "description": "Resend API 邮件开关",
        "enabled": True,
        "rollout_percent": 100,
    },
    {
        "code": "notify.telegram",
        "name": "Telegram 通道",
        "description": "Telegram Bot 通知开关",
        "enabled": True,
        "rollout_percent": 100,
    },
    {
        "code": "notify.whatsapp",
        "name": "WhatsApp 通道",
        "description": "WhatsApp Cloud API 通知开关",
        "enabled": True,
        "rollout_percent": 100,
    },
    {
        "code": "notify.webhook",
        "name": "Webhook 通道",
        "description": "通用 Webhook 通知开关",
        "enabled": True,
        "rollout_percent": 100,
    },
    {
        "code": "dashboard.beta",
        "name": "新版仪表盘（灰度）",
        "description": "按 user_id 稳定分桶；rollout_percent 控制放量比例",
        "enabled": False,
        "rollout_percent": 0,
    },
]


# ---------- 通知通道蓝图 ----------
# 5 条预置通道各一份空壳；默认 disabled，运营在后台填完 config 再开启。
# code 约定：`<用途>_<type后缀>`，方便业务代码引用。
_NOTIFICATION_CHANNEL_BLUEPRINT: list[dict[str, object]] = [
    {
        "code": "primary_email_smtp",
        "name": "主邮箱（SMTP）",
        "type": "EMAIL_SMTP",
        "description": "默认邮件通道；密码重置 / 忘记密码邮件走这里",
        "config": {
            "host": "",
            "port": 465,
            "username": "",
            "password": "",
            "from_addr": "no-reply@example.com",
            "from_name": "Admin 系统",
            "use_ssl": True,
        },
        "sort_order": 10,
    },
    {
        "code": "primary_email_resend",
        "name": "主邮箱（Resend）",
        "type": "EMAIL_RESEND",
        "description": "走 Resend API 的邮件通道；替换 SMTP 主通道时启用",
        "config": {
            "api_key": "",
            "from_addr": "no-reply@example.com",
            "from_name": "Admin 系统",
        },
        "sort_order": 11,
    },
    {
        "code": "ops_telegram",
        "name": "运营告警 Telegram",
        "type": "TELEGRAM",
        "description": "运营群告警通道；订单异常 / 系统故障等推这里",
        "config": {"bot_token": "", "chat_id": ""},
        "sort_order": 20,
    },
    {
        "code": "support_whatsapp",
        "name": "客服 WhatsApp",
        "type": "WHATSAPP",
        "description": "WhatsApp 客服通道（海外场景）",
        "config": {"phone_number_id": "", "access_token": "", "to_number": ""},
        "sort_order": 30,
    },
    {
        "code": "alerts_webhook",
        "name": "通用 Webhook",
        "type": "WEBHOOK",
        "description": "往飞书 / 钉钉 / Slack incoming webhook 推",
        "config": {"url": "", "signing_secret": ""},
        "sort_order": 40,
    },
]


# ---------- 公告蓝图 ----------
_NOTICE_BLUEPRINT: list[dict[str, str | int]] = [
    {
        "title": "欢迎使用后台管理系统",
        "summary": "系统已完成初始化，您可以从左侧菜单开始管理各模块。",
        "content": (
            "# 欢迎\n\n"
            "后台管理系统已就绪：\n\n"
            "- 超级管理员账号：`admin` / `admin123`（**请立即修改密码**）\n"
            "- 预置角色：`admin` / `operator` / `viewer`，可按需分配给新用户\n"
            "- 组织架构、数据字典、系统配置均已填充标准示例\n\n"
            "开始使用前建议完成三件事：\n\n"
            "1. 登录后进入 **账号中心** 修改密码\n"
            "2. 在 **用户管理** 创建团队成员并分配角色\n"
            "3. 在 **系统配置** 的 site 分组补全站点名称与备案号\n"
        ),
        "status": int(NoticeStatus.PUBLISHED),
    },
]


async def _get_or_create_role(
    session: AsyncSession,
    code: str,
    name: str,
    description: str,
) -> Role:
    """按 code 查找角色；不存在则创建。"""
    existing = (await session.execute(select(Role).where(Role.code == code))).scalar_one_or_none()
    if existing is not None:
        return existing
    role = Role(code=code, name=name, description=description)
    session.add(role)
    await session.flush()
    print(f"  + 创建角色 {code} ({name})")
    return role


async def _get_or_create_admin(session: AsyncSession) -> User:
    """按用户名查找超管账号；不存在则用默认密码创建。"""
    existing = (
        await session.execute(select(User).where(User.username == ADMIN_USERNAME))
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    admin = User(
        username=ADMIN_USERNAME,
        password_hash=hash_password(ADMIN_INITIAL_PASSWORD),
        real_name="系统管理员",
        status=UserStatus.ACTIVE,
    )
    session.add(admin)
    await session.flush()
    print(f"  + 创建超管账号 {ADMIN_USERNAME} / {ADMIN_INITIAL_PASSWORD}")
    print("    ⚠️  首次登录后请立即修改密码！")
    return admin


async def _ensure_user_has_role(session: AsyncSession, user: User, role: Role) -> None:
    """保证 UserRole 关联存在。"""
    assert user.id is not None
    assert role.id is not None
    existing = (
        await session.execute(
            select(UserRole).where(
                UserRole.user_id == user.id,
                UserRole.role_id == role.id,
            )
        )
    ).scalar_one_or_none()
    if existing is None:
        session.add(UserRole(user_id=user.id, role_id=role.id))
        await session.flush()
        print(f"  + 为 {user.username} 绑定角色 {role.code}")


async def _seed_menu_tree(session: AsyncSession) -> dict[str, int]:
    """按蓝图建立菜单树；返回 code → id 映射供角色授权使用。"""
    code_to_id: dict[str, int] = {}
    # 先查一遍已有菜单
    for row in (await session.execute(select(Menu))).scalars().all():
        assert row.id is not None
        code_to_id[row.code] = row.id

    for item in _MENU_BLUEPRINT:
        code = item["code"]
        assert isinstance(code, str)
        if code in code_to_id:
            continue
        parent_code = item["parent_code"]
        parent_id = code_to_id.get(parent_code) if isinstance(parent_code, str) else None
        type_name = item["type"]
        assert isinstance(type_name, str)
        menu_type = MenuType[type_name]
        name = item["name"]
        assert isinstance(name, str)
        sort_order = item.get("sort_order") or 0
        assert isinstance(sort_order, int)
        path = item.get("path")
        icon = item.get("icon")
        menu = Menu(
            code=code,
            name=name,
            type=menu_type,
            parent_id=parent_id,
            path=path if isinstance(path, str) else None,
            icon=icon if isinstance(icon, str) else None,
            sort_order=sort_order,
        )
        session.add(menu)
        await session.flush()
        assert menu.id is not None
        code_to_id[code] = menu.id
        print(f"  + 创建菜单 {code} ({name})")
    return code_to_id


async def _seed_roles_with_menus(
    session: AsyncSession,
    menu_code_to_id: dict[str, int],
) -> None:
    """建业务角色 + 绑定菜单权限（superadmin 走通配，不在此处理）。"""
    for role_def in _ROLE_BLUEPRINT:
        code = role_def["code"]
        name = role_def["name"]
        description = role_def["description"]
        menu_codes = role_def["menus"]
        assert isinstance(code, str)
        assert isinstance(name, str)
        assert isinstance(description, str)
        assert isinstance(menu_codes, list)

        role = await _get_or_create_role(session, code, name, description)
        assert role.id is not None

        existing_links = (
            (await session.execute(select(RoleMenu).where(RoleMenu.role_id == role.id)))
            .scalars()
            .all()
        )
        existing_menu_ids = {link.menu_id for link in existing_links}

        for menu_code in menu_codes:
            assert isinstance(menu_code, str)
            menu_id = menu_code_to_id.get(menu_code)
            if menu_id is None or menu_id in existing_menu_ids:
                continue
            session.add(RoleMenu(role_id=role.id, menu_id=menu_id))
            print(f"  + 角色 {code} 授权菜单 {menu_code}")
        await session.flush()


async def _seed_depts(session: AsyncSession) -> None:
    """按蓝图建部门树。"""
    code_to_id: dict[str, int] = {}
    for row in (await session.execute(select(Dept))).scalars().all():
        assert row.id is not None
        code_to_id[row.code] = row.id

    for item in _DEPT_BLUEPRINT:
        code = item["code"]
        assert isinstance(code, str)
        if code in code_to_id:
            continue
        parent_code = item["parent_code"]
        parent_id = code_to_id.get(parent_code) if isinstance(parent_code, str) else None
        name = item["name"]
        sort_order = item.get("sort_order") or 0
        assert isinstance(name, str)
        assert isinstance(sort_order, int)
        dept = Dept(code=code, name=name, parent_id=parent_id, sort_order=sort_order)
        session.add(dept)
        await session.flush()
        assert dept.id is not None
        code_to_id[code] = dept.id
        print(f"  + 创建部门 {code} ({name})")


async def _seed_positions(session: AsyncSession) -> None:
    """按蓝图建岗位。"""
    existing = {row.code for row in (await session.execute(select(Position))).scalars().all()}
    for item in _POSITION_BLUEPRINT:
        code = item["code"]
        name = item["name"]
        sort_order = item["sort_order"]
        assert isinstance(code, str)
        assert isinstance(name, str)
        assert isinstance(sort_order, int)
        if code in existing:
            continue
        session.add(Position(code=code, name=name, sort_order=sort_order))
        print(f"  + 创建岗位 {code} ({name})")
    await session.flush()


async def _seed_levels(session: AsyncSession) -> None:
    """按蓝图建职级。"""
    existing = {row.code for row in (await session.execute(select(Level))).scalars().all()}
    for item in _LEVEL_BLUEPRINT:
        code = item["code"]
        name = item["name"]
        sort_order = item["sort_order"]
        assert isinstance(code, str)
        assert isinstance(name, str)
        assert isinstance(sort_order, int)
        if code in existing:
            continue
        session.add(Level(code=code, name=name, sort_order=sort_order))
        print(f"  + 创建职级 {code}")
    await session.flush()


async def _seed_dicts(session: AsyncSession) -> None:
    """按蓝图建字典类型 + 条目。"""
    type_code_to_id: dict[str, int] = {}
    for row in (await session.execute(select(DictType))).scalars().all():
        assert row.id is not None
        type_code_to_id[row.code] = row.id

    for dict_def in _DICT_BLUEPRINT:
        type_code = dict_def["code"]
        type_name = dict_def["name"]
        description = dict_def.get("description")
        items = dict_def["items"]
        assert isinstance(type_code, str)
        assert isinstance(type_name, str)
        assert isinstance(items, list)

        type_id = type_code_to_id.get(type_code)
        if type_id is None:
            dt = DictType(
                code=type_code,
                name=type_name,
                description=description if isinstance(description, str) else None,
            )
            session.add(dt)
            await session.flush()
            assert dt.id is not None
            type_id = dt.id
            type_code_to_id[type_code] = type_id
            print(f"  + 创建字典类型 {type_code} ({type_name})")

        existing_keys = {
            row.key
            for row in (await session.execute(select(DictItem).where(DictItem.type_id == type_id)))
            .scalars()
            .all()
        }
        for item in items:
            assert isinstance(item, dict)
            key = item["key"]
            label = item["label"]
            sort_order = item.get("sort_order", 0)
            assert isinstance(key, str)
            assert isinstance(label, str)
            assert isinstance(sort_order, int)
            if key in existing_keys:
                continue
            session.add(DictItem(type_id=type_id, key=key, label=label, sort_order=sort_order))
            print(f"    + 字典 {type_code} 新增条目 {key} ({label})")
        await session.flush()


async def _seed_configs(session: AsyncSession) -> None:
    """按蓝图建系统配置。"""
    existing = {row.key for row in (await session.execute(select(Config))).scalars().all()}
    for item in _CONFIG_BLUEPRINT:
        key = item["key"]
        assert isinstance(key, str)
        if key in existing:
            continue
        name = item["name"]
        value = item["value"]
        group_name = item["group_name"]
        description = item.get("description")
        sort_order = item.get("sort_order", 0)
        assert isinstance(name, str)
        assert isinstance(value, str)
        assert isinstance(group_name, str)
        assert isinstance(sort_order, int)
        session.add(
            Config(
                key=key,
                name=name,
                value=value,
                group_name=group_name,
                description=description if isinstance(description, str) else None,
                sort_order=sort_order,
            )
        )
        print(f"  + 创建配置 {key}")
    await session.flush()


async def _seed_member_levels(session: AsyncSession) -> None:
    """按蓝图建 C 端会员等级。"""
    existing = {row.code for row in (await session.execute(select(MemberLevel))).scalars().all()}
    for item in _MEMBER_LEVEL_BLUEPRINT:
        code = item["code"]
        assert isinstance(code, str)
        if code in existing:
            continue
        name = item["name"]
        description = item.get("description")
        min_points = item["min_points"]
        discount_rate = item["discount_rate"]
        sort_order = item["sort_order"]
        assert isinstance(name, str)
        assert isinstance(min_points, int)
        assert isinstance(discount_rate, int)
        assert isinstance(sort_order, int)
        session.add(
            MemberLevel(
                code=code,
                name=name,
                description=description if isinstance(description, str) else None,
                min_points=min_points,
                discount_rate=discount_rate,
                sort_order=sort_order,
            )
        )
        print(f"  + 创建会员等级 {code} ({name})")
    await session.flush()


async def _seed_feature_flags(session: AsyncSession) -> None:
    """按蓝图建 feature flag，已存在则跳过。"""
    existing = {row.code for row in (await session.execute(select(FeatureFlag))).scalars().all()}
    for item in _FEATURE_FLAG_BLUEPRINT:
        code = item["code"]
        assert isinstance(code, str)
        if code in existing:
            continue
        name = item["name"]
        description = item.get("description")
        enabled = item["enabled"]
        rollout = item["rollout_percent"]
        assert isinstance(name, str)
        assert isinstance(enabled, bool)
        assert isinstance(rollout, int)
        session.add(
            FeatureFlag(
                code=code,
                name=name,
                description=description if isinstance(description, str) else None,
                enabled=enabled,
                rollout_percent=rollout,
            )
        )
        print(f"  + 创建 feature flag {code} (enabled={enabled}, rollout={rollout}%)")
    await session.flush()


async def _seed_notification_channels(session: AsyncSession) -> None:
    """预置 5 条通道空壳；默认 disabled，运营在管理页填 config 再启用。"""
    existing = {
        row.code for row in (await session.execute(select(NotificationChannel))).scalars().all()
    }
    for item in _NOTIFICATION_CHANNEL_BLUEPRINT:
        code = item["code"]
        assert isinstance(code, str)
        if code in existing:
            continue
        name = item["name"]
        type_raw = item["type"]
        description = item.get("description")
        config = item.get("config") or {}
        sort_order = item.get("sort_order", 0)
        assert isinstance(name, str)
        assert isinstance(type_raw, str)
        assert isinstance(config, dict)
        assert isinstance(sort_order, int)
        session.add(
            NotificationChannel(
                code=code,
                name=name,
                type=NotificationType[type_raw],
                description=description if isinstance(description, str) else None,
                enabled=False,
                config=config,
                sort_order=sort_order,
            )
        )
        print(f"  + 创建通知通道 {code} (type={type_raw})")
    await session.flush()


async def _seed_notices(session: AsyncSession, author: User) -> None:
    """按蓝图建公告。按 title 去重（种子公告只会有一两条）。"""
    existing_titles = {row.title for row in (await session.execute(select(Notice))).scalars().all()}
    for item in _NOTICE_BLUEPRINT:
        title = item["title"]
        assert isinstance(title, str)
        if title in existing_titles:
            continue
        summary = item.get("summary")
        content = item.get("content", "")
        status = item.get("status", int(NoticeStatus.DRAFT))
        assert isinstance(content, str)
        assert isinstance(status, int)
        session.add(
            Notice(
                title=title,
                summary=summary if isinstance(summary, str) else None,
                content=content,
                status=NoticeStatus(status),
                author_user_id=author.id,
            )
        )
        print(f"  + 创建公告 {title}")
    await session.flush()


async def seed() -> None:
    """主入口：建菜单 → 角色 → 超管 → 组织 → 字典 → 配置 → 公告 → 刷 Casbin。"""
    print("🌱 开始 seed...")

    factory = get_session_factory()
    async with factory() as session:
        print("📋 菜单：")
        menu_code_to_id = await _seed_menu_tree(session)

        print("👥 角色：")
        super_role = await _get_or_create_role(
            session,
            SUPERADMIN_ROLE_CODE,
            "超级管理员",
            "系统内置，拥有全部权限；请勿删除",
        )
        await _seed_roles_with_menus(session, menu_code_to_id)

        print("👤 超管账号：")
        admin = await _get_or_create_admin(session)
        await _ensure_user_has_role(session, admin, super_role)

        print("🏢 组织架构：")
        await _seed_depts(session)
        await _seed_positions(session)
        await _seed_levels(session)

        print("📚 数据字典：")
        await _seed_dicts(session)

        print("⚙️  系统配置：")
        await _seed_configs(session)

        print("🪪 会员等级：")
        await _seed_member_levels(session)

        print("🚦 Feature Flags：")
        await _seed_feature_flags(session)

        print("📮 通知通道：")
        await _seed_notification_channels(session)

        print("📢 公告：")
        await _seed_notices(session, admin)

        await session.commit()

        print("🔄 重建 Casbin policy 快照 ...")
        await rebuild_policies_from_db(session)

    await dispose_enforcer()
    await dispose_engine()
    print("✅ seed 完成")


if __name__ == "__main__":
    asyncio.run(seed())
