"""管理后台只读投影的契约测试（总览 / 审核队列 / 在线会话 / 设置投影）。

设计：
- 全部用真实 HTTP 打被测服务，不 mock 数据库：这些端点本身就是 SQL 函数投影，
  用替身测等于没测。
- 没有 QA_BASE_URL 时整文件 skip，不阻塞本机无库门禁（ci_gate 会打印 [SKIP]）。
- 会话通过账号登录拿到（QA_USERNAME/QA_PASSWORD），也可直接给 QA_ADMIN_COOKIE。

运行：
    QA_BASE_URL=https://your-server.example QA_USERNAME=... QA_PASSWORD=... \
        pytest tests/test_admin_console.py -q
"""
from __future__ import annotations

import json
import os

import httpx
import pytest

BASE = os.environ.get("QA_BASE_URL", "")
USERNAME = os.environ.get("QA_USERNAME", "")
PASSWORD = os.environ.get("QA_PASSWORD", "")
ORIGIN = os.environ.get("QA_ORIGIN", BASE)

pytestmark = pytest.mark.skipif(not BASE, reason="QA_BASE_URL 未设置：这些端点需要真实服务与数据库")

SECRET_MARKERS = ("token_digest", "password", "private_key", "invitation_digest")


def _login() -> httpx.Client:
    """工作台登录 + 建立交流区会话，返回带两套 cookie 的客户端。"""
    if not (USERNAME and PASSWORD):
        pytest.skip("QA_USERNAME / QA_PASSWORD 未设置")
    client = httpx.Client(base_url=BASE, timeout=20.0, verify=False)
    created = client.post("/api/session", json={"username": USERNAME, "password": PASSWORD})
    assert created.status_code == 200, created.text
    community = client.post("/api/community/workspace-session", headers={"Origin": ORIGIN})
    assert community.status_code == 201, community.text
    return client


@pytest.fixture(scope="module")
def admin() -> httpx.Client:
    client = _login()
    yield client
    client.close()


@pytest.fixture(scope="module")
def anonymous() -> httpx.Client:
    client = httpx.Client(base_url=BASE, timeout=20.0, verify=False)
    yield client
    client.close()


@pytest.mark.parametrize("path", [
    "/api/community/admin/overview",
    "/api/community/admin/moderation-queue",
    "/api/community/admin/sessions",
    "/api/community/admin/settings",
])
def test_anonymous_is_rejected(anonymous: httpx.Client, path: str) -> None:
    """没有交流区会话时四个端点都必须 401，不能漏成 200。"""
    response = anonymous.get(path)
    assert response.status_code == 401, f"{path} -> {response.status_code}"


@pytest.mark.parametrize("path", [
    "/api/community/admin/overview",
    "/api/community/admin/moderation-queue",
    "/api/community/admin/sessions",
    "/api/community/admin/settings",
])
def test_responses_are_not_cacheable(admin: httpx.Client, path: str) -> None:
    """治理数据一律 no-store：任何中间层都不许缓存。"""
    response = admin.get(path)
    assert response.status_code == 200, response.text
    assert "no-store" in response.headers.get("cache-control", "")


def test_overview_shape(admin: httpx.Client) -> None:
    payload = admin.get("/api/community/admin/overview").json()
    for key in ("members", "sessions", "posts", "questions", "audit"):
        assert key in payload, f"总览缺少 {key}"
    assert payload["members"]["total"] >= 0
    assert payload["posts"]["pending"] >= 0
    assert isinstance(payload["recent_audit"], list)
    assert payload["generated_at"]


def test_moderation_queue_shape(admin: httpx.Client) -> None:
    payload = admin.get("/api/community/admin/moderation-queue").json()
    assert isinstance(payload["posts"], list)
    assert isinstance(payload["questions"], list)
    assert payload["posts_total"] >= len(payload["posts"])
    for item in payload["posts"]:
        assert item["state"] == "pending"
        assert item["author_name"]
        assert item["title"]
        assert len(item["excerpt"]) <= 280


def test_moderation_queue_limit_is_clamped(admin: httpx.Client) -> None:
    """limit 超出 1..50 时边界要明确：越界走统一错误信封，不静默截断。"""
    for query in ("limit=0", "limit=51"):
        response = admin.get("/api/community/admin/moderation-queue?" + query)
        assert response.status_code == 400, f"{query} -> {response.status_code}"
        payload = response.json()
        assert payload["code"] == "VALIDATION_ERROR"
        assert payload["fields"][0]["loc"] == ["query", "limit"]
    assert admin.get("/api/community/admin/moderation-queue?limit=50").status_code == 200


def test_sessions_never_leak_digest(admin: httpx.Client) -> None:
    response = admin.get("/api/community/admin/sessions?include_expired=true")
    assert response.status_code == 200
    body = response.text
    for marker in SECRET_MARKERS:
        assert marker not in body, f"会话列表泄露了 {marker}"
    payload = json.loads(body)
    assert isinstance(payload["items"], list)
    for item in payload["items"]:
        assert set(item) >= {
            "member_id", "display_name", "role", "status", "workspace_owner",
            "member_version", "session_count", "first_seen", "last_seen",
            "expires_at", "all_expired",
        }
        assert item["session_count"] >= 1


def test_sessions_include_expired_switch(admin: httpx.Client) -> None:
    """默认只看在线；显式 include_expired 才带过期成员，且在线口径不变。"""
    live = admin.get("/api/community/admin/sessions").json()
    every = admin.get("/api/community/admin/sessions?include_expired=true").json()
    assert len(every["items"]) >= len(live["items"])
    assert all(not item["all_expired"] for item in live["items"])
    assert live["live_total"] == every["live_total"]


def test_settings_is_readonly_projection(admin: httpx.Client) -> None:
    payload = admin.get("/api/community/admin/settings").json()
    assert payload["readonly"] is True
    assert isinstance(payload["groups"], list) and len(payload["groups"]) >= 3
    keys = [item["key"] for group in payload["groups"] for item in group["items"]]
    assert "session_seconds" in keys and "attachment_member_bytes" in keys
    for group in payload["groups"]:
        assert group["title"]
        for item in group["items"]:
            assert item["label"] and item["source"]
            assert item["value"] not in ("", None)


def test_settings_has_no_write_route(admin: httpx.Client) -> None:
    """设置是只读投影：写方法必须回 405 统一信封，不能悄悄接受写入。"""
    for method in ("PUT", "PATCH", "POST"):
        response = admin.request(method, "/api/community/admin/settings",
                                 headers={"Origin": ORIGIN}, json={})
        assert response.status_code == 405, f"{method} -> {response.status_code}"
        assert response.json()["code"] == "METHOD_NOT_ALLOWED"


def test_delegated_to_sql_imperative_guard(admin: httpx.Client) -> None:
    """授权下放到 SQL：伪造的 43 字节会话会被 SQL 授权函数拒成 403，不会返回空结果。"""
    forged = httpx.Client(base_url=BASE, timeout=20.0, verify=False,
                          cookies={"__Secure-community_session": "a" * 43})
    try:
        response = forged.get("/api/community/admin/overview")
        assert response.status_code == 403, f"forged -> {response.status_code} {response.text}"
        assert "payload" not in response.text
    finally:
        forged.close()
