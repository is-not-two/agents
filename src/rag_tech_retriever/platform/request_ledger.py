"""请求台账：把每个 API 请求的模块、状态、业务码与耗时落库，供诊断页聚合。

设计约束：
- 热路径只进内存队列，落库在后台线程批量完成；队列满时丢弃并计数，绝不阻塞请求。
- 只记录路径模板（不含查询串与正文），身份只记类别（owner/member/anonymous），
  不落 cookie、令牌、IP 或提交内容。
- 台账自身故障不改变业务响应，只在诊断里显式暴露（可用性、丢弃数、flush 失败数）。
- 采样开关只控制「进不进队列」，不改判定口径：`all` 全量；`problem` 只留
  status>=400 或耗时达到「留意」档的请求（省库）。采样模式下被记录集合是有偏样本，
  错误率与 p95 不参与健康判定，只按 5xx 计数判，且结果里显式标注，避免误读。
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

WINDOWS = {"15m": "15 minutes", "1h": "1 hour", "6h": "6 hours", "24h": "24 hours", "7d": "7 days"}

# all=全量入账；problem=只记错误与慢请求（量大时省库，判定口径见 _health）。
SAMPLE_MODES = ("all", "problem")

# 顺序敏感：更长的前缀必须排在更短的之前（/api/agent-memory 先于 /api/agent）。
MODULE_RULES: tuple[tuple[str, str, str], ...] = (
    ("/api/community/", "community", "社区"),
    ("/api/knowledge", "knowledge", "知识"),
    ("/api/bookmarks", "knowledge", "知识"),
    ("/api/query", "search", "检索"),
    ("/api/search", "search", "检索"),
    ("/api/eval", "search", "检索"),
    ("/api/jobs", "jobs", "求职"),
    ("/api/resume", "jobs", "求职"),
    ("/api/interview", "jobs", "求职"),
    ("/api/planning", "planning", "规划"),
    ("/api/stages", "planning", "规划"),
    ("/api/history", "planning", "规划"),
    ("/api/lessons", "planning", "规划"),
    ("/api/agent-memory", "agent", "助手"),
    ("/api/agent", "agent", "助手"),
    ("/api/capabilities", "agent", "助手"),
    ("/api/collaboration", "agent", "助手"),
    ("/api/workflow", "agent", "助手"),
    ("/api/task", "agent", "助手"),
    ("/api/queue", "agent", "助手"),
    ("/api/runs", "agent", "助手"),
    ("/api/admin", "system", "系统"),
    ("/api/status", "system", "系统"),
    ("/api/mcp", "system", "系统"),
    ("/api/backup", "system", "系统"),
    ("/api/export", "system", "系统"),
    ("/api/import", "system", "系统"),
    ("/api/private", "system", "系统"),
    ("/api/trash", "system", "系统"),
    ("/api/notifications", "system", "系统"),
    ("/api/diagnostics", "system", "系统"),
    ("/api/session", "system", "系统"),
    ("/mcp", "mcp", "MCP"),
)


def module_of(path: str) -> tuple[str, str]:
    """把请求路径映射到业务模块；未知前缀归入 other，绝不抛错。"""
    for prefix, module, label in MODULE_RULES:
        if path.startswith(prefix):
            return module, label
    return "other", "其他"


HINTS = {
    "content_blocked": "内容触发服务端词库拦截：修改正文后重试，输入已保留。",
    "invalid_content": "正文格式或长度不符合要求：检查字数与不可见字符。",
    "policy_unavailable": "内容检查暂不可用：保留输入稍后重试，不要改写绕过。",
    "request_conflict": "同一请求编号被用于不同内容：先刷新，再确认是否已提交过。",
    "VERSION_CONFLICT": "版本已过期：刷新后基于当前版本重新提交。",
    "identity_changed": "会话成员已变化：重新核对身份，本次输入不会发给另一位成员。",
    "RATE_LIMITED": "触发限流：按 Retry-After 等待后重试；持续出现需检查调用方频率。",
    "UNAUTHORIZED": "未登录或会话过期：重新登录。",
    "FORBIDDEN": "身份无权执行该操作：核对角色，不要用其他账号代操作。",
    "NOT_FOUND": "对象不存在或已撤回：确认 id 与可见性。",
    "VALIDATION_ERROR": "入参不合法：查看字段位置与规则说明。",
    "PAYLOAD_TOO_LARGE": "请求体超限：减小文件或分批提交。",
    "INTERNAL": "服务端异常：按 request_id 查台账与 journalctl 定位堆栈。",
}


class RequestLedger:
    """内存队列 + 批量落库；查询走同一事务封装，失败向上抛给路由层。"""

    def __init__(self, transaction: Callable, *, retention_days: int = 7, flush_size: int = 200,
                 max_queue: int = 5000, flush_interval: float = 2.0,
                 alert_5xx: int = 3, alert_error_rate: float = 50.0, alert_slow_ms: int = 2000,
                 attention_error_rate: float = 10.0, attention_slow_ms: int = 800,
                 sample_mode: str = "all") -> None:
        self._transaction = transaction
        self._retention_days = max(1, min(retention_days, 90))
        self._flush_size = max(1, flush_size)
        self._max_queue = max(100, max_queue)
        self._flush_interval = max(0.2, flush_interval)
        self._queue: deque[tuple] = deque()
        self._lock = threading.Lock()
        self.available = True
        self.dropped = 0
        self.flush_failures = 0
        self.last_flush_at: float | None = None
        self.last_error = ""
        # 判定阈值：problem 需要明确的坏信号（5xx/高错误率/极慢），attention 只提示。
        self._alert_5xx = max(1, alert_5xx)
        self._alert_rate = float(alert_error_rate)
        self._alert_slow = max(1, alert_slow_ms)
        self._attention_rate = float(attention_error_rate)
        self._attention_slow = max(1, attention_slow_ms)
        mode = (sample_mode or "all").strip().lower()
        self._sample_mode = mode if mode in SAMPLE_MODES else "all"
        self.sampled_out = 0

    @property
    def sampled(self) -> bool:
        """采样模式下被记录集合是有偏样本，比率类指标不可用于判定。"""
        return self._sample_mode != "all"

    # ---- 写入侧 -------------------------------------------------------------
    def should_record(self, status: int, duration_ms: int) -> bool:
        """采样开关的唯一判定点：默认全量；problem 模式只留错误与慢请求。"""
        if not self.sampled:
            return True
        return status >= 400 or duration_ms >= self._attention_slow

    def record(self, *, request_id: str, method: str, path: str, status: int, code: str,
               duration_ms: int, actor_kind: str) -> None:
        """热路径调用：只入队；任何异常都被吞掉，不能影响响应。"""
        module, _ = module_of(path)
        elapsed = max(0, int(duration_ms))
        if not self.should_record(int(status), elapsed):
            with self._lock:
                self.sampled_out += 1
            return
        row = (request_id[:64], module, method[:8], path[:300], int(status), (code or "")[:64],
               elapsed, actor_kind[:16])
        with self._lock:
            if len(self._queue) >= self._max_queue:
                self.dropped += 1
                return
            self._queue.append(row)

    def _drain(self, limit: int) -> list[tuple]:
        with self._lock:
            rows = []
            while self._queue and len(rows) < limit:
                rows.append(self._queue.popleft())
            return rows

    def _requeue(self, rows: list[tuple]) -> None:
        with self._lock:
            for row in reversed(rows):
                if len(self._queue) < self._max_queue:
                    self._queue.appendleft(row)
                else:
                    self.dropped += 1

    def flush(self) -> int:
        """同步批量写入；失败把行放回队列并计数，不抛给调用方。"""
        rows = self._drain(self._flush_size)
        if not rows:
            return 0
        try:
            with self._transaction() as cur:
                cur.executemany(
                    "INSERT INTO public.request_ledger"
                    "(request_id,module,method,path,status,code,duration_ms,actor_kind)"
                    " VALUES(%s,%s,%s,%s,%s,%s,%s,%s)",
                    rows,
                )
        except Exception as exc:  # noqa: BLE001 - 台账失败不影响业务，计数后重试
            self.flush_failures += 1
            self.last_error = str(exc)[:200]
            self._requeue(rows)
            return 0
        self.last_flush_at = time.time()
        self.available = True
        self.last_error = ""
        return len(rows)

    async def flush_loop(self) -> None:
        """后台循环：按间隔 flush 并按天清理；取消时静默退出。"""
        import asyncio

        last_prune = 0.0
        while True:
            try:
                await asyncio.sleep(self._flush_interval)
                await asyncio.to_thread(self.flush)
                if time.time() - last_prune > 3600:
                    await asyncio.to_thread(self.prune)
                    last_prune = time.time()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - 循环本身不能死
                self.last_error = str(exc)[:200]

    def prune(self, batch: int = 5000) -> int:
        """删除保留期外的记录；分批避免长事务。"""
        removed = 0
        try:
            while True:
                with self._transaction() as cur:
                    cur.execute(
                        "DELETE FROM public.request_ledger WHERE id IN ("
                        " SELECT id FROM public.request_ledger WHERE at < now() - make_interval(days => %s)"
                        " ORDER BY at LIMIT %s)",
                        (self._retention_days, batch),
                    )
                    count = cur.rowcount
                removed += max(0, count)
                if count < batch:
                    break
        except Exception as exc:  # noqa: BLE001 - 清理失败不影响业务
            self.last_error = str(exc)[:200]
        return removed

    # ---- 查询侧 -------------------------------------------------------------
    def _window(self, value: str) -> str:
        return WINDOWS.get(value, WINDOWS["1h"])

    def summary(self, window: str = "1h") -> dict:
        span = self._window(window)
        with self._transaction() as cur:
            cur.execute(
                "SELECT module, count(*) AS total,"
                " count(*) FILTER (WHERE status >= 500) AS server_errors,"
                " count(*) FILTER (WHERE status BETWEEN 400 AND 499) AS client_errors,"
                " coalesce(percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms)::int, 0) AS p95,"
                " coalesce(max(duration_ms), 0) AS max_ms"
                " FROM public.request_ledger WHERE at > now() - %s::interval"
                " GROUP BY module ORDER BY total DESC",
                (span,),
            )
            modules = cur.fetchall()
            cur.execute(
                "SELECT DISTINCT ON (module) module, request_id, path, status, code, at"
                " FROM public.request_ledger WHERE at > now() - %s::interval AND status >= 400"
                " ORDER BY module, at DESC",
                (span,),
            )
            last_errors = {row["module"]: dict(row) for row in cur.fetchall()}
            cur.execute(
                "SELECT code, count(*) AS count FROM public.request_ledger"
                " WHERE at > now() - %s::interval AND code <> '' GROUP BY code ORDER BY count DESC, code LIMIT 10",
                (span,),
            )
            codes = cur.fetchall()
            cur.execute(
                "SELECT count(*) AS total, count(*) FILTER (WHERE status >= 400) AS errors"
                " FROM public.request_ledger WHERE at > now() - %s::interval",
                (span,),
            )
            totals = cur.fetchone() or {"total": 0, "errors": 0}
        labels = {module: label for _, module, label in MODULE_RULES}
        sampled = self.sampled
        items = []
        for row in modules:
            module = row["module"]
            total = int(row["total"] or 0)
            errors = int(row["server_errors"] or 0) + int(row["client_errors"] or 0)
            error_rate = round(errors / total * 100, 1) if total else 0.0
            p95 = int(row["p95"] or 0)
            level, reasons = self._health(total, int(row["server_errors"] or 0), error_rate, p95,
                                          sampled=sampled)
            items.append({
                "module": module,
                "label": labels.get(module, "其他"),
                "requests": total,
                "server_errors": int(row["server_errors"] or 0),
                "client_errors": int(row["client_errors"] or 0),
                # 采样模式下这两个数只描述「被记录的那部分」，标成 None 以免被当成全局率。
                "error_rate": None if sampled else error_rate,
                "p95_ms": None if sampled else p95,
                "max_ms": int(row["max_ms"] or 0),
                "health": {"level": level, "reasons": reasons},
                "last_error": _serialize(last_errors.get(module)),
            })
        total = int(totals["total"] or 0)
        errors = int(totals["errors"] or 0)
        return {
            "window": window if window in WINDOWS else "1h",
            "generated_at": time.time(),
            "totals": {
                "requests": total,
                "errors": errors,
                "error_rate": None if sampled else (round(errors / total * 100, 1) if total else 0.0),
            },
            "sampling": {
                "mode": self._sample_mode,
                "skipped": self.sampled_out,
                "rates_usable": not sampled,
                "note": ("采样模式：只记录 status>=400 或耗时≥留意档的请求，"
                         "错误率与 p95 不代表全局，判定只按 5xx 次数。") if sampled else "",
            },
            "modules": items,
            "attention": [
                {"module": item["module"], "label": item["label"], "level": item["health"]["level"],
                 "reasons": item["health"]["reasons"]}
                for item in items if item["health"]["level"] != "ok"
            ],
            "thresholds": {
                "problem_5xx": self._alert_5xx,
                "problem_error_rate": self._alert_rate,
                "problem_p95_ms": self._alert_slow,
                "attention_error_rate": self._attention_rate,
                "attention_p95_ms": self._attention_slow,
            },
            "top_codes": [{"code": row["code"], "count": int(row["count"]),
                           "hint": HINTS.get(row["code"], "")} for row in codes],
            "self": self.status(),
        }

    def status(self) -> dict:
        with self._lock:
            queued = len(self._queue)
        return {
            "available": self.available,
            "queued": queued,
            "dropped": self.dropped,
            "flush_failures": self.flush_failures,
            "last_flush_at": self.last_flush_at,
            "last_error": self.last_error,
            "retention_days": self._retention_days,
            "sample_mode": self._sample_mode,
            "sample_skipped": self.sampled_out,
        }

    def requests_page(self, *, module: str | None = None, errors_only: bool = False,
                      before_id: int | None = None, limit: int = 50) -> dict:
        size = max(1, min(limit, 200))
        clauses, args = [], []
        if module:
            clauses.append("module = %s")
            args.append(module)
        if errors_only:
            clauses.append("status >= 400")
        if before_id:
            clauses.append("id < %s")
            args.append(before_id)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        args.append(size + 1)
        with self._transaction() as cur:
            cur.execute(
                "SELECT id, request_id, module, method, path, status, code, duration_ms, actor_kind, at"
                f" FROM public.request_ledger{where} ORDER BY id DESC LIMIT %s",
                tuple(args),
            )
            rows = cur.fetchall()
        items = [_serialize(row) for row in rows[:size]]
        return {"items": items, "next": str(rows[size - 1]["id"]) if len(rows) > size else None}

    def receipt(self, request_id: str) -> dict | None:
        with self._transaction() as cur:
            cur.execute(
                "SELECT id, request_id, module, method, path, status, code, duration_ms, actor_kind, at"
                " FROM public.request_ledger WHERE request_id = %s ORDER BY id DESC LIMIT 1",
                (request_id,),
            )
            row = cur.fetchone()
        if not row:
            return None
        item = _serialize(row)
        item["hint"] = HINTS.get(item["code"], "")
        item["outcome"] = "ok" if item["status"] < 400 else ("server_error" if item["status"] >= 500 else "client_error")
        return item


    def _health(self, total: int, server_errors: int, error_rate: float, p95_ms: int,
                sampled: bool = False) -> tuple[str, list[str]]:
        """按阈值给出 ok/attention/problem；只有明确的坏信号才升级为 problem。

        采样模式下被记录集合只含错误与慢请求，错误率必然接近 100%、p95 必然是慢档，
        两者都不反映真实情况，因此只按 5xx 次数判定，避免一开采样就全员 problem。
        """
        problem: list[str] = []
        attention: list[str] = []
        if server_errors >= self._alert_5xx:
            problem.append(f"5xx {server_errors} 次")
        elif server_errors:
            attention.append(f"5xx {server_errors} 次")
        if not sampled:
            if total >= 5 and error_rate >= self._alert_rate:
                problem.append(f"错误率 {error_rate}%")
            elif total >= 5 and error_rate >= self._attention_rate:
                attention.append(f"错误率 {error_rate}%")
            if p95_ms >= self._alert_slow:
                problem.append(f"p95 {p95_ms}ms")
            elif p95_ms >= self._attention_slow:
                attention.append(f"p95 {p95_ms}ms")
        if problem:
            return "problem", problem + attention
        if attention:
            return "attention", attention
        return "ok", []


def _serialize(row) -> dict | None:
    if not row:
        return None
    data = dict(row)
    if "at" in data and data["at"] is not None:
        data["at"] = data["at"].isoformat()
    if "id" in data:
        data["id"] = str(data["id"])
    return data
