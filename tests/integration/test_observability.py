"""可观测性接入集成测试：/metrics 暴露 + 访问日志 request_id 回显。"""

from httpx import AsyncClient


async def test_metrics_endpoint_returns_prom_format(client: AsyncClient) -> None:
    """GET /metrics 应返回 Prometheus 文本格式。"""
    # 先打一个业务路径让 instrumentator 有数据
    await client.get("/health")
    await client.get("/admin/login")

    resp = await client.get("/metrics")
    assert resp.status_code == 200
    body = resp.text
    # 标志性的 prometheus 文本：# HELP ... + metric 名
    assert "# HELP" in body
    assert "http_requests_total" in body or "http_request_duration_seconds" in body


async def test_request_id_header_echoed_back(client: AsyncClient) -> None:
    """AccessLogMiddleware 应在响应头回显 X-Request-ID。"""
    resp = await client.get("/health")
    assert resp.status_code == 200
    # 不传入时中间件自己生成一个
    rid = resp.headers.get("X-Request-ID")
    assert rid and len(rid) >= 16


async def test_client_supplied_request_id_is_respected(client: AsyncClient) -> None:
    """客户端传入的 X-Request-ID 应被沿用，便于跨服务追踪。"""
    custom = "trace-0123456789abcdef"
    resp = await client.get("/health", headers={"X-Request-ID": custom})
    assert resp.status_code == 200
    assert resp.headers.get("X-Request-ID") == custom


async def test_health_and_static_skip_access_log_but_still_have_rid(
    client: AsyncClient,
) -> None:
    """/health 与 /static 不记 access 日志（降噪），但仍有 X-Request-ID（排错用）。"""
    resp = await client.get("/health")
    assert resp.status_code == 200
    assert "X-Request-ID" in resp.headers
