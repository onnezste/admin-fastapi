"""JWT 签发/校验 unit test。"""

from datetime import UTC, datetime, timedelta

import jwt
import pytest

from app.core.config import get_settings
from app.core.security import (
    TokenPayload,
    TokenType,
    create_access_token,
    create_refresh_token,
    decode_token,
)


@pytest.fixture(autouse=True)
def _prepare_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """确保 Settings 里有必填字段，且各用例独立；清理 lru_cache。"""
    get_settings.cache_clear()
    monkeypatch.setenv("APP_SECRET_KEY", "unit-test-secret-key-32-bytes-long-xx")
    monkeypatch.setenv("POSTGRES_DB", "test")
    monkeypatch.setenv("POSTGRES_USER", "test")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test")


def test_access_token_roundtrip() -> None:
    """签发 access token 再解码应得到同一 subject + type=access。"""
    token = create_access_token(42)
    payload = decode_token(token)

    assert isinstance(payload, TokenPayload)
    assert payload.sub == "42"
    assert payload.type == TokenType.ACCESS
    assert len(payload.jti) == 32  # uuid4 hex


def test_refresh_token_has_refresh_type() -> None:
    """refresh token 的 type claim 应为 refresh。"""
    payload = decode_token(create_refresh_token("user-007"))
    assert payload.type == TokenType.REFRESH
    assert payload.sub == "user-007"


def test_tokens_have_distinct_jti() -> None:
    """连续签两个 token 应有不同 jti，保证可独立吊销。"""
    p1 = decode_token(create_access_token(1))
    p2 = decode_token(create_access_token(1))
    assert p1.jti != p2.jti


def test_access_token_default_expiration() -> None:
    """默认 access token 过期时间约等于配置里的 access_token_expire_minutes。"""
    payload = decode_token(create_access_token(1))
    delta = payload.exp - payload.iat
    settings = get_settings()
    assert delta == timedelta(minutes=settings.access_token_expire_minutes)


def test_refresh_token_default_expiration() -> None:
    """refresh token 过期与配置的天数一致。"""
    payload = decode_token(create_refresh_token(1))
    delta = payload.exp - payload.iat
    settings = get_settings()
    assert delta == timedelta(days=settings.refresh_token_expire_days)


def test_decode_rejects_expired_token() -> None:
    """手动构造一个已过期的 token，decode 应抛 ExpiredSignatureError。"""
    settings = get_settings()
    past = datetime.now(UTC) - timedelta(hours=1)
    expired = jwt.encode(
        {
            "sub": "1",
            "type": "access",
            "jti": "x",
            "iat": past - timedelta(minutes=15),
            "exp": past,
        },
        settings.app_secret_key.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(expired)


def test_decode_rejects_wrong_signature(monkeypatch: pytest.MonkeyPatch) -> None:
    """使用不同密钥签的 token 不能被当前密钥验通过。"""
    evil = jwt.encode(
        {
            "sub": "1",
            "type": "access",
            "jti": "x",
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        "a-completely-different-secret-key",
        algorithm="HS256",
    )
    with pytest.raises(jwt.InvalidSignatureError):
        decode_token(evil)


def test_extra_claims_flow_into_payload_raw() -> None:
    """额外 claim 应出现在原始解码结果里，但 TokenPayload 只承诺固定字段。"""
    token = create_access_token(1, extra_claims={"role": "admin"})
    settings = get_settings()
    raw = jwt.decode(
        token,
        settings.app_secret_key.get_secret_value(),
        algorithms=[settings.jwt_algorithm],
    )
    assert raw["role"] == "admin"
