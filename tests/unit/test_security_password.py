"""密码哈希 unit test。"""

from app.core.security import hash_password, verify_password


def test_hash_produces_argon2id_prefix() -> None:
    """哈希结果应带 argon2id 的标识前缀。"""
    hashed = hash_password("p@ssw0rd")
    assert hashed.startswith("$argon2id$")


def test_hash_is_non_deterministic() -> None:
    """两次哈希相同明文应得到不同结果（因为盐随机）。"""
    assert hash_password("secret") != hash_password("secret")


def test_verify_accepts_correct_password() -> None:
    """正确密码应验证通过。"""
    stored = hash_password("correct-password-!")
    assert verify_password("correct-password-!", stored) is True


def test_verify_rejects_wrong_password() -> None:
    """错误密码应被拒。"""
    stored = hash_password("right")
    assert verify_password("wrong", stored) is False


def test_verify_returns_false_on_malformed_hash() -> None:
    """遇到格式非法的存库哈希应返回 False（不抛异常），让上层统一当作"密码错误"处理。"""
    assert verify_password("any", "not-a-valid-hash") is False


def test_hash_handles_long_passwords() -> None:
    """argon2 无 bcrypt 的 72 字节限制；超长密码不应被截断。"""
    password = "x" * 200
    stored = hash_password(password)
    assert verify_password(password, stored) is True
    # 尾部截断后长度不同的密码不应被误判为匹配
    assert verify_password("x" * 72, stored) is False
