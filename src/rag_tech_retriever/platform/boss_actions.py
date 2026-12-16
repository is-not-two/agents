"""Boss 直聘自动动作：提案 → 人工确认 → 执行回执，复用 C-lite 门禁语义。

设计约束（与 agent/capability_runtime.py、agent/collaboration.py 对齐）：
- 审批状态存 ``agent_session``（私有审计，不进公共导出/回收站），data.kind="boss_action"；
- 不新增 record kind / 表，避免 DB CHECK 漂移（RECORD_KINDS 强约束）；
- 状态：pending → awaiting_confirmation → approved → executed / rejected / failed；
  只有进入 approved 才允许扩展执行；重复确认用 version CAS 拒绝；
- 批准要求精确文案，沿用协作/通知的显式确认模式；
- 预算按自然日计数（打招呼/回复分开），触顶即拒绝新提案，写回 data.usage；
- 幂等键：action + lead_id + 业务键，命中既有提案不重复创建。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from rag_tech_retriever.domains.life_planning import DomainError, text
from rag_tech_retriever.platform.record_store import RecordMissing, RecordStore, VersionConflict

KIND = "agent_session"
DATA_KIND = "boss_action"
APPROVE_WORD = "确认执行该 Boss 动作"

STATE_PENDING = "awaiting_confirmation"
STATE_APPROVED = "approved"
STATE_EXECUTED = "executed"
STATE_REJECTED = "rejected"
STATE_FAILED = "failed"
VALID_STATES = {STATE_PENDING, STATE_APPROVED, STATE_EXECUTED, STATE_REJECTED, STATE_FAILED}
ACTIONS = {"greet", "reply"}

DEFAULT_LIMITS = {"greet": 20, "reply": 50}


class BossActionService:
    """用现有 agent_session 承载 Boss 动作审批，语义对齐 AgentRuntime.confirm。"""

    def __init__(self, store: RecordStore, limits: dict | None = None,
                 timezone_offset_minutes: int = 480) -> None:
        if type(timezone_offset_minutes) is not int or not -720 <= timezone_offset_minutes <= 840:
            raise DomainError("Boss 动作时区配置无效")
        self.store = store
        # 每日额度按配置时区的自然日，与求职周报保持同一口径（默认 +480）。
        self.tz = timezone(timedelta(minutes=timezone_offset_minutes))
        configured = dict(DEFAULT_LIMITS)
        for key in configured:
            value = (limits or {}).get(key)
            if value is not None:
                if type(value) is not int or not 1 <= value <= 1000:
                    raise DomainError(f"Boss {key} 每日上限配置无效")
                configured[key] = value
        self.limits = configured

    def _today(self) -> str:
        return datetime.now(self.tz).date().isoformat()

    def _scan(self) -> tuple[list[dict], dict]:
        """一次列出动作提案与今日用量；扫描有界，最坏为当前审计量。"""
        rows = [row for row in self.store.list(KIND) if row["data"].get("kind") == DATA_KIND]
        today = self._today()
        usage = {"day": today, "greet": 0, "reply": 0}
        for row in rows:
            data = row["data"]
            if data.get("date") != today:
                continue
            if data.get("state") in {STATE_APPROVED, STATE_EXECUTED}:
                action = data.get("action")
                if action in usage:
                    usage[action] += 1
        return rows, usage

    def propose(self, action: str, lead_id: str, content: str, *, key: str = "",
                company: str = "", role: str = "") -> dict:
        """生成待确认提案；同业务键幂等，不重复建单。"""
        if action not in ACTIONS:
            raise DomainError("Boss 动作类型不支持")
        lead_id = text(lead_id, "岗位 ID", 100, True)
        content = text(content, "动作内容", 2000, True)
        identity = key or f"{action}:{lead_id}:{content}"
        rows, usage = self._scan()
        for row in rows:
            if row["data"].get("idempotency_key") == identity:
                return {"replayed": True, "action": row, "usage": usage}
        if usage[action] >= self.limits[action]:
            raise DomainError(f"今日{('打招呼' if action == 'greet' else '回复')}已达上限 {self.limits[action]} 次")
        data = {
            "kind": DATA_KIND, "state": STATE_PENDING, "action": action,
            "lead_id": lead_id, "company": text(company, "公司", 160),
            "role": text(role, "岗位", 160), "content": content,
            "idempotency_key": text(identity, "幂等键", 400, True),
            "date": self._today(), "usage": usage,
            "confirmation": APPROVE_WORD,
            "proposed_at": datetime.now(timezone.utc).isoformat(), "approved_at": "", "executed_at": "",
            "result": {}, "notes": [],
        }
        return {"replayed": False, "action": self.store.save(KIND, data), "usage": usage}

    def confirm(self, record_id: str, version: int, approve: bool, confirmation: str) -> dict:
        """CAS 确认：精确文案 + 状态/版本校验；拒绝无副作用，确认只允许一次。"""
        row = self.store.get(record_id)
        if row["kind"] != KIND or row["data"].get("kind") != DATA_KIND:
            raise RecordMissing("Boss 动作提案不存在")
        if row["version"] != version or row["data"]["state"] != STATE_PENDING:
            raise VersionConflict("提案已处理或版本改变，请重新读取")
        if not approve:
            data = {**row["data"], "state": STATE_REJECTED, "notes": ["用户拒绝，未执行"]}
            return self.store.save(KIND, data, record_id, version)
        if confirmation != APPROVE_WORD:
            raise DomainError(f"确认文案必须为「{APPROVE_WORD}」")
        # 二次预算校验：提案到确认之间可能已有其他动作执行。
        _, usage = self._scan()
        action = row["data"]["action"]
        if usage[action] >= self.limits[action]:
            raise DomainError("今日该类动作已执行到上限，未放行")
        data = {**row["data"], "state": STATE_APPROVED,
                "approved_at": datetime.now(timezone.utc).isoformat(), "usage": usage}
        return self.store.save(KIND, data, record_id, version)

    def receipt(self, record_id: str, version: int, ok: bool, detail: str = "") -> dict:
        """扩展执行回执：只有 approved 状态可结案，重复回执被 CAS 拒绝。"""
        row = self.store.get(record_id)
        if row["kind"] != KIND or row["data"].get("kind") != DATA_KIND:
            raise RecordMissing("Boss 动作提案不存在")
        if row["version"] != version or row["data"]["state"] != STATE_APPROVED:
            raise VersionConflict("提案未处于已批准状态，回执无效")
        data = {**row["data"],
                "state": STATE_EXECUTED if ok else STATE_FAILED,
                "executed_at": datetime.now(timezone.utc).isoformat(),
                "result": {"ok": bool(ok), "detail": text(detail, "执行回执", 2000)}}
        return self.store.save(KIND, data, record_id, version)

    def list_actions(self, limit: int = 50) -> dict:
        rows, usage = self._scan()
        rows.sort(key=lambda r: r["data"].get("proposed_at", ""), reverse=True)
        return {"actions": rows[:limit], "usage": usage, "limits": self.limits,
                "confirmation": APPROVE_WORD}
