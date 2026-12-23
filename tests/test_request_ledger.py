"""请求台账的纯逻辑契约：模块映射、身份类别、队列上限、采样开关与健康判定。

不连数据库；落库与聚合由 8771 真实验收覆盖（见 acceptance-8771/EVIDENCE.md）。
"""

import unittest
from datetime import datetime, timezone

from rag_tech_retriever.common.middleware.request_ledger import actor_kind_of
from rag_tech_retriever.platform.request_ledger import (
    HINTS,
    SAMPLE_MODES,
    RequestLedger,
    _serialize,
    module_of,
)


class ModuleMapping(unittest.TestCase):
    def test_known_prefixes(self):
        cases = {
            "/api/community/questions": "community",
            "/api/community/cases/123/messages": "community",
            "/api/knowledge": "knowledge",
            "/api/jobs/leads": "jobs",
            "/api/planning": "planning",
            "/api/agent-memory/confirm": "agent",
            "/api/admin/request-ledger/summary": "system",
            "/mcp": "mcp",
        }
        for path, expected in cases.items():
            self.assertEqual(module_of(path)[0], expected, path)

    def test_unknown_prefix_is_other(self):
        self.assertEqual(module_of("/api/not-registered")[0], "other")
        self.assertEqual(module_of("/static/vue/index.html")[0], "other")


class ActorKind(unittest.TestCase):
    def scope(self, cookie: bytes = b""):
        headers = [(b"cookie", cookie)] if cookie else []
        return {"type": "http", "headers": headers}

    def test_identity_classes(self):
        self.assertEqual(actor_kind_of(self.scope()), "anonymous")
        self.assertEqual(actor_kind_of(self.scope(b"workspace_session=abc")), "owner")
        self.assertEqual(actor_kind_of(self.scope(b"__Secure-community_session=abc")), "member")
        # 两者同时存在时以工作台所有者身份为准
        self.assertEqual(actor_kind_of(self.scope(b"workspace_session=a; __Secure-community_session=b")), "owner")


class QueueBounds(unittest.TestCase):
    def test_overflow_drops_without_blocking(self):
        ledger = RequestLedger(lambda: None, max_queue=100)
        for n in range(250):
            ledger.record(request_id=f"r{n}", method="GET", path="/api/knowledge", status=200,
                          code="", duration_ms=5, actor_kind="owner")
        status = ledger.status()
        self.assertEqual(status["queued"], 100)
        self.assertEqual(status["dropped"], 150)
        self.assertTrue(status["available"])

    def test_serialize_shapes(self):
        row = {"id": 7, "request_id": "abc", "at": datetime(2026, 12, 2, tzinfo=timezone.utc)}
        data = _serialize(row)
        self.assertEqual(data["id"], "7")
        self.assertTrue(data["at"].startswith("2026-12-02T"))
        self.assertIsNone(_serialize(None))

    def test_hints_cover_error_codes_used_by_community(self):
        for code in ("content_blocked", "request_conflict", "VERSION_CONFLICT", "RATE_LIMITED", "UNAUTHORIZED"):
            self.assertTrue(HINTS.get(code), code)


class HealthLevels(unittest.TestCase):
    """模块健康判定：只有明确坏信号才升级 problem。"""

    def ledger(self, **kwargs):
        return RequestLedger(lambda: None, **kwargs)

    def test_ok_attention_problem(self):
        ledger = self.ledger()
        self.assertEqual(ledger._health(100, 0, 2.0, 120)[0], "ok")
        self.assertEqual(ledger._health(100, 1, 2.0, 120), ("attention", ["5xx 1 次"]))
        level, reasons = ledger._health(100, 3, 50.0, 2500)
        self.assertEqual(level, "problem")
        self.assertIn("5xx 3 次", reasons)
        self.assertIn("错误率 50.0%", reasons)
        self.assertIn("p95 2500ms", reasons)

    def test_small_sample_does_not_alert_on_rate(self):
        ledger = self.ledger()
        # 3 条里 1 条 404 = 33%，样本太小，不按错误率升级
        self.assertEqual(ledger._health(3, 0, 33.3, 90)[0], "ok")

    def test_thresholds_are_configurable(self):
        strict = self.ledger(alert_5xx=1, alert_error_rate=5, alert_slow_ms=100)
        self.assertEqual(strict._health(10, 1, 10.0, 120)[0], "problem")


class SampleMode(unittest.TestCase):
    """采样开关：只控制入账集合，不能让采样本身造出假告警。"""

    def ledger(self, mode="all", **kwargs):
        return RequestLedger(lambda: None, sample_mode=mode, **kwargs)

    def record(self, ledger, status=200, duration_ms=5, path="/api/knowledge"):
        ledger.record(request_id="r", method="GET", path=path, status=status,
                      code="", duration_ms=duration_ms, actor_kind="owner")

    def test_default_is_all(self):
        ledger = self.ledger()
        self.assertEqual(ledger.status()["sample_mode"], "all")
        self.assertFalse(ledger.sampled)
        self.record(ledger, status=200, duration_ms=5)
        self.assertEqual(ledger.status()["queued"], 1)

    def test_unknown_mode_falls_back_to_all(self):
        # 填错值不能悄悄关掉入账，必须退回最保守的全量
        self.assertEqual(self.ledger(mode="problme").status()["sample_mode"], "all")
        self.assertEqual(self.ledger(mode="").status()["sample_mode"], "all")
        self.assertIn("problem", SAMPLE_MODES)

    def test_problem_mode_keeps_only_errors_and_slow(self):
        ledger = self.ledger(mode="problem")
        self.assertTrue(ledger.sampled)
        self.record(ledger, status=200, duration_ms=5)       # 正常快请求：跳过
        self.record(ledger, status=404, duration_ms=5)       # 错误：留
        self.record(ledger, status=200, duration_ms=900)     # 达到留意档 800ms：留
        self.record(ledger, status=503, duration_ms=4000)    # 5xx 且慢：留
        status = ledger.status()
        self.assertEqual(status["queued"], 3)
        self.assertEqual(status["sample_skipped"], 1)

    def test_attention_slow_controls_cutoff(self):
        ledger = self.ledger(mode="problem", attention_slow_ms=3000)
        self.record(ledger, status=200, duration_ms=2500)
        self.assertEqual(ledger.status()["queued"], 0)
        self.assertEqual(ledger.status()["sample_skipped"], 1)

    def test_sampled_health_ignores_rates(self):
        ledger = self.ledger()
        # 采样模式下全体被记录样本都是错误/慢请求，比率不能当全局信号
        self.assertEqual(ledger._health(20, 0, 100.0, 5000, sampled=True)[0], "ok")
        # 5xx 计数在被记录集合里仍是真值，仍可告警
        self.assertEqual(ledger._health(20, 3, 100.0, 5000, sampled=True)[0], "problem")
        self.assertEqual(ledger._health(20, 1, 100.0, 5000, sampled=True), ("attention", ["5xx 1 次"]))


if __name__ == "__main__":
    unittest.main()
