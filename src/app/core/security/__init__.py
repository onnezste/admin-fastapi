"""安全工具：密码哈希 + JWT 签发/校验 + 吊销黑名单 + 账号锁定。

通过此包重新导出常用 API，上层调用只需 `from app.core.security import ...`。
"""

from app.core.security.blacklist import is_revoked as jwt_is_revoked
from app.core.security.blacklist import revoke as jwt_revoke
from app.core.security.lockout import (
    LockoutConfig,
    clear_failures,
    is_locked,
    record_failure,
)
from app.core.security.password import hash_password, verify_password
from app.core.security.tokens import (
    TokenPayload,
    TokenType,
    create_access_token,
    create_refresh_token,
    decode_token,
)

__all__ = [
    "LockoutConfig",
    "TokenPayload",
    "TokenType",
    "clear_failures",
    "create_access_token",
    "create_refresh_token",
    "decode_token",
    "hash_password",
    "is_locked",
    "jwt_is_revoked",
    "jwt_revoke",
    "record_failure",
    "verify_password",
]
