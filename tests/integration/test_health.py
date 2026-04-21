"""健康检查端点集成测试。

验证 FastAPI 工厂能正确装配、ASGI 路由可响应。
这是脚手架期最小 smoke test，后续会叠加 DB / 鉴权 / 业务模块的集成测试。
"""

from httpx import AsyncClient


async def test_health_endpoint_returns_ok(client: AsyncClient) -> None:
    """GET /health 应返回 200 与 {'status': 'ok'}。"""
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
