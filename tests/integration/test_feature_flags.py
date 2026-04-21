"""Feature flag 评估 + 缓存失效测试。"""

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.feature_flag import FeatureFlag
from app.services.feature_flag import invalidate, is_enabled


async def test_missing_flag_is_disabled(db_session: AsyncSession) -> None:
    """没建的 flag 默认关。"""
    assert await is_enabled(db_session, "does.not.exist") is False


async def test_fully_enabled_flag_true(db_session: AsyncSession) -> None:
    db_session.add(FeatureFlag(code="fx.full", name="x", enabled=True, rollout_percent=100))
    await db_session.commit()
    await invalidate("fx.full")
    assert await is_enabled(db_session, "fx.full") is True


async def test_disabled_flag_short_circuits(db_session: AsyncSession) -> None:
    """enabled=False 时 rollout_percent=100 也关。"""
    db_session.add(FeatureFlag(code="fx.off", name="x", enabled=False, rollout_percent=100))
    await db_session.commit()
    await invalidate("fx.off")
    assert await is_enabled(db_session, "fx.off") is False


async def test_rollout_stable_per_subject(db_session: AsyncSession) -> None:
    """固定主体多次判定结果一致；不同主体统计分布合理。"""
    db_session.add(FeatureFlag(code="fx.r50", name="x", enabled=True, rollout_percent=50))
    await db_session.commit()
    await invalidate("fx.r50")

    first_run = [await is_enabled(db_session, "fx.r50", subject=str(i)) for i in range(200)]
    second_run = [await is_enabled(db_session, "fx.r50", subject=str(i)) for i in range(200)]
    # 同主体两次一致
    assert first_run == second_run
    # 200 主体下 50% 分配应落在 70-130 区间（宽松区间避免 flaky）
    bucket = sum(first_run)
    assert 70 <= bucket <= 130, f"bucket={bucket} 偏离 50% 预期"


async def test_no_subject_rollout_only_full(db_session: AsyncSession) -> None:
    """不传 subject 时，非 100% 灰度一律返 False（保守）。"""
    db_session.add(FeatureFlag(code="fx.r10", name="x", enabled=True, rollout_percent=10))
    await db_session.commit()
    await invalidate("fx.r10")
    assert await is_enabled(db_session, "fx.r10") is False


async def test_cache_invalidation_reflects_update(db_session: AsyncSession) -> None:
    """改 enabled 后 invalidate 能让下次判定拿最新值。"""
    flag = FeatureFlag(code="fx.toggle", name="x", enabled=False, rollout_percent=100)
    db_session.add(flag)
    await db_session.commit()
    await invalidate("fx.toggle")
    assert await is_enabled(db_session, "fx.toggle") is False

    flag.enabled = True
    db_session.add(flag)
    await db_session.commit()
    await invalidate("fx.toggle")
    assert await is_enabled(db_session, "fx.toggle") is True
