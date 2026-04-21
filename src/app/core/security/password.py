"""密码哈希：argon2id。

为什么不用 bcrypt：
- bcrypt 有 72 字节密码长度限制（超过会被截断，无警告）；
- argon2id 是 2015 年 Password Hashing Competition 冠军，抗 GPU/ASIC 攻击更强；
- passlib 配置默认参数已足够现代，无需手动调参。

使用约定：
- 注册 / 改密：`hash_password(plain)` 产出存库；
- 登录：`verify_password(plain, stored_hash)` 做比对；
- 永远不回存、不回显密码原文。
"""

from passlib.context import CryptContext

# schemes 列表首项为默认写入算法；后面是兼容识别算法（如遗留数据库里有 bcrypt 哈希）。
# 现阶段只有 argon2，将来如需迁移可在此处扩充并用 `deprecated="auto"` 自动升级。
_pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")


def hash_password(plain: str) -> str:
    """对明文密码做 argon2id 哈希。

    返回值形如 `$argon2id$v=19$m=65536,t=3,p=4$...`，包含算法参数，
    下次验证时 passlib 会自动识别。
    """
    hashed: str = _pwd_context.hash(plain)
    return hashed


def verify_password(plain: str, stored_hash: str) -> bool:
    """验证明文密码是否与存库哈希匹配。

    - 哈希格式异常时返回 False（不抛异常），让上层以"密码错误"统一处理；
    - 使用 passlib 的常量时间比较，防止时序攻击。
    """
    try:
        ok: bool = _pwd_context.verify(plain, stored_hash)
    except ValueError:
        # 存储的哈希格式非法（老数据 / 脏数据），等同"密码错误"
        return False
    return ok
