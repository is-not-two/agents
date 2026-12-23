"""权限矩阵测试（与 docs/authz/matrix.json 同源，禁止两处各写一遍）。

设计：
- 矩阵即用例：每个 (权限点, 角色) 生成一条断言，共 20 × 3 可测组合（member 全 deny 也要测）。
- 没有可用环境时整文件 skip，不阻塞本机没库的门禁（ci_gate 会打印 [SKIP]，符合项目约定）。
- 未实现的端点返回 404/405 时记为 xfail 而非 fail，让它先成为 TODO 清单。

运行：
    QA_BASE_URL=http://127.0.0.1:8771 pytest tests/test_authz_matrix.py -q

环境变量：
    QA_BASE_URL      被测服务（默认不设 → 整文件 skip）
    QA_OWNER_SESSION / QA_ADMIN_SESSION / QA_MOD_SESSION / QA_MEMBER_SESSION
                     四个角色的会话 Cookie（不设时该角色用例 skip）
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

MATRIX = json.loads((Path(__file__).resolve().parents[1] / "docs" / "authz" / "matrix.json").read_text("utf-8"))

BASE = os.environ.get("QA_BASE_URL")
SESSIONS = {
    "owner": os.environ.get("QA_OWNER_SESSION", ""),
    "admin": os.environ.get("QA_ADMIN_SESSION", ""),
    "moderator": os.environ.get("QA_MOD_SESSION", ""),
    "member": os.environ.get("QA_MEMBER_SESSION", ""),
}

# 权限点 → (方法, 路径模板, 载荷)。只列“后台治理类”动作；读类用 GET。
ENDPOINTS: dict[str, tuple[str, str, dict]] = {
    "org:read": ("GET", "/api/community/admin/org", {}),
    "org:update": ("PATCH", "/api/community/admin/org", {"name": "qa"}),
    "member:read": ("GET", "/api/community/admin/members", {}),
    "member:invite": ("POST", "/api/community/admin/invites", {"email": "qa@example.com", "role": "member"}),
    "member:suspend": ("POST", "/api/community/admin/members/{mid}/commands", {"action": "suspend", "reason": "qa", "expected_version": 1}),
    "member:restore": ("POST", "/api/community/admin/members/{mid}/commands", {"action": "restore", "reason": "qa", "expected_version": 1}),
    "member:role:assign": ("POST", "/api/community/admin/members/{mid}/commands", {"action": "set_role", "role": "member", "reason": "qa", "expected_version": 1}),
    "member:session:revoke": ("POST", "/api/community/admin/members/{mid}/commands", {"action": "revoke_sessions", "reason": "qa", "expected_version": 1}),
    "member:export": ("GET", "/api/community/admin/members/export", {}),
    "space:manage": ("GET", "/api/community/admin/spaces", {}),
    "content:read_all": ("GET", "/api/community/admin/posts?scope=all", {}),
    "content:moderate": ("POST", "/api/community/admin/posts/{pid}/moderate", {"action": "hide", "reason": "qa"}),
    "question:review": ("POST", "/api/community/admin/questions/{qid}/review", {"action": "publish", "reason": "qa"}),
    "help:review": ("POST", "/api/community/admin/help-requests/{hid}/review", {"action": "publish", "reason": "qa"}),
    "help:assign": ("POST", "/api/community/admin/cases/{cid}/select", {"application_id": "a_1", "reason": "qa"}),
    "attachment:release": ("POST", "/api/community/admin/files/{fid}/release", {"decision": "clean", "reason": "qa"}),
    "abuse:handle": ("GET", "/api/community/admin/abuse", {}),
    "audit:read": ("GET", "/api/community/admin/audit", {}),
    "audit:export": ("GET", "/api/community/admin/audit/export?format=jsonl", {}),
    "settings:write": ("PATCH", "/api/community/admin/settings", {"sampling": "all"}),
}

PLACEHOLDERS = {"mid": "m_qa_target", "pid": "p_1", "qid": "q_1", "hid": "h_1", "cid": "c_1", "fid": "f_1"}

pytestmark = pytest.mark.skipif(not BASE, reason="QA_BASE_URL 未设置：权限矩阵需要真实实例")


def _client(role: str) -> httpx.Client:
    cookie = SESSIONS[role]
    if not cookie:
        pytest.skip(f"{role} 会话未设置（QA_{role.upper()}_SESSION）")
    return httpx.Client(base_url=BASE, cookies={"session": cookie}, timeout=10.0, follow_redirects=False)


@pytest.mark.parametrize("perm", [p["id"] for p in MATRIX["permissions"]])
@pytest.mark.parametrize("role", MATRIX["roles"])
def test_matrix(perm: str, role: str) -> None:
    """按矩阵断言：allow → 非 403；cond → 不断言（见 test_conditions）；deny → 必须 403。"""
    grant = next(p for p in MATRIX["permissions"] if p["id"] == perm)["grants"][role]
    if grant == "cond":
        pytest.skip("有条件授权，由 test_conditions 覆盖")
    if perm not in ENDPOINTS:
        pytest.skip("端点未登记")

    method, path, body = ENDPOINTS[perm]
    for key, value in PLACEHOLDERS.items():
        path = path.replace("{" + key + "}", value)
    if "{mid}" in path:
        path = path.replace("{mid}", PLACEHOLDERS["mid"])

    with _client(role) as client:
        resp = client.request(method, path, json=body or None,
                              headers={"X-Request-Id": f"qa-{role}-{perm.replace(':', '-')}"})

    if resp.status_code in (404, 405):
        pytest.xfail(f"端点未实现：{method} {path} → {resp.status_code}")

    if grant == "deny":
        assert resp.status_code == 403, f"{role} 不该能 {perm}，实际 {resp.status_code}: {resp.text[:200]}"
        code = (resp.json() or {}).get("code") or (resp.json() or {}).get("detail", {}).get("code")
        assert code in {"capability_denied", "forbidden", None}, f"错误码不规范：{code}"
    else:
        assert resp.status_code != 403, f"{role} 应当可以 {perm}，却被拒：{resp.text[:200]}"


@pytest.mark.skipif(not BASE, reason="QA_BASE_URL 未设置")
@pytest.mark.parametrize("case", [
    # (描述, 角色, 动作, 目标, 期望码, 期望 code)
    ("不能治理自己",         "owner", "suspend", "self",        403, "self_governance"),
    ("owner 永不是目标",     "owner", "suspend", "owner_target", 403, "owner_protected"),
    ("最后一名管理员不可停用", "owner", "suspend", "last_admin",  409, "last_admin"),
    ("admin 不能授 owner",   "admin", "set_role", "member",      403, "privilege_escalation"),
    ("moderator 不能改角色",  "moderator", "set_role", "member",    403, "capability_denied"),
])
def test_conditions(case) -> None:
    desc, role, action, target, expect_status, expect_code = case
    body = {"action": action, "reason": "qa", "expected_version": 1}
    if action == "set_role":
        body["role"] = "owner"
    with _client(role) as client:
        resp = client.post(f"/api/community/admin/members/{target}/commands", json=body,
                           headers={"X-Request-Id": f"qa-cond-{role}-{action}-{target}"})
    if resp.status_code in (404, 405):
        pytest.xfail(f"{desc}：端点未实现")
    assert resp.status_code == expect_status, f"{desc}：期望 {expect_status}，实际 {resp.status_code}"
    payload = resp.json() or {}
    code = payload.get("code") or payload.get("detail", {}).get("code")
    assert code == expect_code, f"{desc}：期望 code={expect_code}，实际 {code}"


@pytest.mark.skipif(not BASE, reason="QA_BASE_URL 未设置")
def test_idempotent_replay() -> None:
    """同 request_id 重放：第二次返回同一结果且标记 replayed。"""
    body = {"action": "suspend", "reason": "qa-idem", "expected_version": 1}
    rid = "qa-idem-fixed-1"
    with _client("owner") as client:
        first = client.post("/api/community/admin/members/m_qa_target/commands", json=body,
                            headers={"X-Request-Id": rid})
        second = client.post("/api/community/admin/members/m_qa_target/commands", json=body,
                             headers={"X-Request-Id": rid})
    if first.status_code in (404, 405):
        pytest.xfail("端点未实现")
    assert second.status_code == first.status_code
    assert (second.json() or {}).get("replayed") is True
