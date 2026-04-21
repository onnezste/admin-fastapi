"""config 单元测试：确认 pydantic-settings 正确加载环境变量与派生字段。"""

import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings


def _set_minimal_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """在 tmp 目录下注入一组最小合法的环境变量，避免被项目根 .env 污染。"""
    monkeypatch.chdir("/tmp")
    monkeypatch.setenv("APP_SECRET_KEY", "test-secret-32-bytes-minimum-padding-xx")
    monkeypatch.setenv("POSTGRES_DB", "test_db")
    monkeypatch.setenv("POSTGRES_USER", "test_user")
    monkeypatch.setenv("POSTGRES_PASSWORD", "test_pw")


def test_settings_defaults_when_env_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    """仅提供必填项时，其余字段应落到默认值。"""
    _set_minimal_env(monkeypatch)

    settings = Settings()

    assert settings.app_name == "Admin"
    assert settings.app_env == "development"
    assert settings.app_port == 8030
    assert settings.postgres_host == "127.0.0.1"
    assert settings.postgres_port == 5432
    assert settings.redis_db == 0


def test_settings_secret_password_roundtrip(monkeypatch: pytest.MonkeyPatch) -> None:
    """SecretStr 密码不能被直接暴露，但 get_secret_value 可取原文。"""
    _set_minimal_env(monkeypatch)

    settings = Settings()

    assert isinstance(settings.postgres_password, SecretStr)
    assert settings.postgres_password.get_secret_value() == "test_pw"
    assert "test_pw" not in repr(settings)


def test_postgres_async_dsn_composes_correctly(monkeypatch: pytest.MonkeyPatch) -> None:
    """postgres_async_dsn 应拼出合法的 asyncpg URL。"""
    _set_minimal_env(monkeypatch)

    settings = Settings()

    assert settings.postgres_async_dsn == (
        "postgresql+asyncpg://test_user:test_pw@127.0.0.1:5432/test_db"
    )


def test_redis_url_without_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """无密码时 redis_url 不应出现空的 `:@` 段。"""
    _set_minimal_env(monkeypatch)

    settings = Settings()

    assert settings.redis_url == "redis://127.0.0.1:6379/0"


def test_redis_url_with_password(monkeypatch: pytest.MonkeyPatch) -> None:
    """有密码时应注入 `:password@` 段。"""
    _set_minimal_env(monkeypatch)
    monkeypatch.setenv("REDIS_PASSWORD", "rp123")

    settings = Settings()

    assert settings.redis_url == "redis://:rp123@127.0.0.1:6379/0"


def test_missing_required_field_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    """缺少必填 app_secret_key 时应抛 ValidationError。"""
    monkeypatch.chdir("/tmp")
    monkeypatch.delenv("APP_SECRET_KEY", raising=False)
    monkeypatch.setenv("POSTGRES_DB", "x")
    monkeypatch.setenv("POSTGRES_USER", "x")
    monkeypatch.setenv("POSTGRES_PASSWORD", "x")

    with pytest.raises(ValidationError):
        Settings()


def test_is_production_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """app_env == 'production' 时 is_production 为真，其余为假。"""
    _set_minimal_env(monkeypatch)

    monkeypatch.setenv("APP_ENV", "production")
    assert Settings().is_production is True

    monkeypatch.setenv("APP_ENV", "development")
    assert Settings().is_production is False
