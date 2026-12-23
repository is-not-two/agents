"""邀请制专注版体验账号与独立数据区（focus_trial schema）。

与站主工作区完全分离：
- 体验账号只由管理员发放的邀请码登录，不读写 workspace_* 表与站主私密库；
- 所有记录按 participant_id 隔离，复合主键 (participant_id, id) 防止跨账号覆盖；
- 只保存邀请码与会话令牌的 SHA-256 摘要；原始邀请码只发放时显示一次；
- 私密区口令按体验账号独立校验，密文与工作区私密区使用同一加密实现。
"""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any
from uuid import uuid4

from psycopg2.extras import Json

from rag_tech_retriever.platform.record_store import (
    RecordMissing,
    StorageError,
    VersionConflict,
)

COOKIE_NAME = "focus_trial_session"
ALLOWED_KINDS = ("plan", "wish", "diary")
_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_CODE_RAW_LENGTH = 20


def normalize_invite_code(value: object) -> str:
    """邀请码归一化：去空白与连字符并转大写；格式非法返回空串。"""

    if not isinstance(value, str):
        return ""
    raw = "".join(ch for ch in value.upper() if ch not in " \t\r\n-")
    if len(raw) < 12 or len(raw) > 64:
        return ""
    return raw if all(ch in _CODE_ALPHABET for ch in raw) else ""


def invite_code_digest(normalized: str) -> str:
    """仅保存邀请码的带域分隔摘要，数据库泄露不能直接还原邀请码。"""

    return hashlib.sha256(("shilie:focus-trial:invite:" + normalized).encode()).hexdigest()


def generate_invite_code() -> str:
    """生成 100 bit 随机邀请码，5 组 4 位便于人工转写。"""

    raw = "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_RAW_LENGTH))
    return "-".join(raw[index:index + 4] for index in range(0, len(raw), 4))


def session_token_digest(token: str) -> str:
    return hashlib.sha256(("shilie:focus-trial:session:" + token).encode()).hexdigest()


class FocusTrialStore:
    """体验账号、会话、规划/私密记录与每日 AI 次数的持久化。

    复用应用的 RecordStore.transaction 连接与 RealDictCursor；所有查询都带
    participant_id 约束，调用方必须先从服务端会话取得已验证的 participant_id。
    """

    def __init__(self, transaction: Callable[[], AbstractContextManager[Any]]) -> None:
        self.transaction = transaction

    @staticmethod
    def _iso(value: Any) -> Any:
        return value.isoformat() if isinstance(value, datetime) else value

    def _row(self, row: Any) -> dict[str, Any] | None:
        if row is None:
            return None
        result = dict(row)
        for key in ("created_at", "updated_at", "expires_at", "last_login_at"):
            if key in result and isinstance(result[key], datetime):
                result[key] = self._iso(result[key])
        if "id" in result and not isinstance(result["id"], str):
            result["id"] = str(result["id"])
        if "participant_id" in result and not isinstance(result["participant_id"], str):
            result["participant_id"] = str(result["participant_id"])
        return result

    # ── 邀请码与账号 ──────────────────────────────────────────────

    def create_participant(self, label: str, days: int | None = 14) -> dict[str, Any]:
        """创建体验账号并返回一次性展示的邀请码。"""

        code = generate_invite_code()
        participant_id = uuid4().hex
        clean_label = (label or "").strip()[:80] or "体验成员"
        with self.transaction() as cur:
            cur.execute(
                "INSERT INTO focus_trial.participants(id, label, code_hash, expires_at) "
                "VALUES (%s::uuid, %s, %s, "
                "CASE WHEN %s IS NULL THEN NULL ELSE now() + make_interval(days => %s) END) "
                "RETURNING id, label, created_at, expires_at",
                (participant_id, clean_label, invite_code_digest(normalize_invite_code(code)),
                 days, days),
            )
            row = self._row(cur.fetchone())
        assert row is not None
        return {
            "id": str(row["id"]),
            "label": row["label"],
            "code": code,
            "created_at": row["created_at"],
            "expires_at": row.get("expires_at"),
        }

    def authenticate_invite(self, raw_code: object) -> dict[str, Any] | None:
        """邀请码换体验账号；无效/过期/撤销都返回 None（不区分原因）。"""

        normalized = normalize_invite_code(raw_code)
        if not normalized:
            return None
        with self.transaction() as cur:
            cur.execute(
                "UPDATE focus_trial.participants SET last_login_at = now() "
                "WHERE code_hash = %s AND revoked_at IS NULL "
                "AND (expires_at IS NULL OR expires_at > now()) "
                "RETURNING id, label, expires_at",
                (invite_code_digest(normalized),),
            )
            return self._row(cur.fetchone())

    def create_session(self, participant_id: str, days: int = 14) -> str:
        """签发随机会话令牌；库里只保存摘要。"""

        token = secrets.token_urlsafe(32)
        with self.transaction() as cur:
            cur.execute("DELETE FROM focus_trial.sessions WHERE expires_at < now() - interval '1 day'")
            cur.execute(
                "INSERT INTO focus_trial.sessions(token_hash, participant_id, expires_at) "
                "VALUES (%s, %s::uuid, now() + make_interval(days => %s))",
                (session_token_digest(token), participant_id, days),
            )
        return token

    def session_participant(self, token: object) -> dict[str, Any] | None:
        """校验会话令牌并返回仍有效的体验账号。"""

        if not isinstance(token, str) or not 20 <= len(token) <= 200:
            return None
        with self.transaction() as cur:
            cur.execute(
                "SELECT p.id, p.label FROM focus_trial.sessions AS s "
                "JOIN focus_trial.participants AS p ON p.id = s.participant_id "
                "WHERE s.token_hash = %s AND s.expires_at > now() "
                "AND p.revoked_at IS NULL "
                "AND (p.expires_at IS NULL OR p.expires_at > now())",
                (session_token_digest(token),),
            )
            return self._row(cur.fetchone())

    def delete_session(self, token: object) -> None:
        if isinstance(token, str) and token:
            with self.transaction() as cur:
                cur.execute(
                    "DELETE FROM focus_trial.sessions WHERE token_hash = %s",
                    (session_token_digest(token),),
                )

    # ── 每日 AI 次数 ─────────────────────────────────────────────

    def consume_ai_turn(self, participant_id: str, daily_limit: int) -> int | None:
        """原子预占一次当日 AI 次数；返回本次计数，已达上限返回 None。"""

        if daily_limit < 1:
            return None
        with self.transaction() as cur:
            cur.execute(
                "INSERT INTO focus_trial.ai_usage AS u(participant_id, day, calls) "
                "VALUES (%s::uuid, (now() AT TIME ZONE 'Asia/Shanghai')::date, 1) "
                "ON CONFLICT (participant_id, day) DO UPDATE "
                "SET calls = u.calls + 1 "
                "WHERE u.calls < %s "
                "RETURNING calls",
                (participant_id, daily_limit),
            )
            row = cur.fetchone()
        return int(row["calls"]) if row else None

    # ── 记录（规划/私密） ────────────────────────────────────────

    def _record(self, row: Any) -> dict[str, Any] | None:
        if row is None:
            return None
        result = dict(row)
        for key in ("created_at", "updated_at"):
            if isinstance(result.get(key), datetime):
                result[key] = result[key].isoformat()
        return result

    def list_records(self, participant_id: str, kind: str, deleted: bool = False) -> list[dict[str, Any]]:
        if kind not in ALLOWED_KINDS:
            raise StorageError("不支持的体验记录类型")
        with self.transaction() as cur:
            cur.execute(
                "SELECT id, kind, version, data, deleted, created_at, updated_at "
                "FROM focus_trial.records WHERE participant_id = %s::uuid "
                "AND kind = %s AND deleted = %s ORDER BY updated_at DESC, id",
                (participant_id, kind, deleted),
            )
            return [self._record(row) for row in cur.fetchall() if row is not None]

    def get_record(self, participant_id: str, record_id: str, include_deleted: bool = False) -> dict[str, Any]:
        with self.transaction() as cur:
            cur.execute(
                "SELECT id, kind, version, data, deleted, created_at, updated_at "
                "FROM focus_trial.records WHERE participant_id = %s::uuid AND id = %s",
                (participant_id, record_id),
            )
            row = self._record(cur.fetchone())
        if not row or (row["deleted"] and not include_deleted):
            raise RecordMissing("记录不存在或已移入回收站")
        return row

    def _save(
        self, cur: Any, participant_id: str, kind: str, data: dict[str, Any],
        record_id: str, version: int | None, *, deleted: bool = False, action: str = "save",
    ) -> dict[str, Any]:
        cur.execute(
            "SELECT id, kind, version, data, deleted, created_at, updated_at "
            "FROM focus_trial.records WHERE participant_id = %s::uuid AND id = %s FOR UPDATE",
            (participant_id, record_id),
        )
        old = cur.fetchone()
        if old is not None:
            if kind != old["kind"]:
                raise RecordMissing("记录不存在或已移入回收站")
            if version != old["version"]:
                raise VersionConflict("内容已更新，请刷新后再修改，避免覆盖其他版本")
            next_version = int(old["version"]) + 1
            cur.execute(
                "UPDATE focus_trial.records SET data = %s, version = %s, deleted = %s, "
                "updated_at = now() WHERE participant_id = %s::uuid AND id = %s "
                "RETURNING id, kind, version, data, deleted, created_at, updated_at",
                (Json(data), next_version, deleted, participant_id, record_id),
            )
        else:
            if version is not None:
                raise RecordMissing("记录不存在")
            if deleted:
                raise RecordMissing("记录不存在")
            next_version = 1
            cur.execute(
                "INSERT INTO focus_trial.records(id, participant_id, kind, version, data, deleted) "
                "VALUES (%s, %s::uuid, %s, 1, %s, false) "
                "RETURNING id, kind, version, data, deleted, created_at, updated_at",
                (record_id, participant_id, kind, Json(data)),
            )
        row = cur.fetchone()
        cur.execute(
            "INSERT INTO focus_trial.record_versions(participant_id, record_id, version, data, "
            "deleted, action) VALUES (%s::uuid, %s, %s, %s, %s, %s)",
            (participant_id, record_id, next_version, Json(data), deleted, action),
        )
        result = self._record(row)
        assert result is not None
        return result

    def save_record(
        self, participant_id: str, kind: str, data: dict[str, Any],
        record_id: str | None = None, version: int | None = None,
    ) -> dict[str, Any]:
        if kind not in ALLOWED_KINDS:
            raise StorageError("不支持的体验记录类型")
        if record_id is not None and version is None:
            raise VersionConflict("编辑必须携带当前版本号，请刷新后重试")
        with self.transaction() as cur:
            return self._save(cur, participant_id, kind, data, record_id or uuid4().hex, version)

    def save_record_once(
        self, participant_id: str, kind: str, data: dict[str, Any], record_id: str,
    ) -> tuple[dict[str, Any], bool]:
        """按（体验账号，记录 ID）只创建一次；已存在则原样返回。"""

        if kind not in ALLOWED_KINDS:
            raise StorageError("不支持的体验记录类型")
        if not record_id:
            raise StorageError("幂等保存必须提供记录 ID")
        with self.transaction() as cur:
            cur.execute(
                "SELECT pg_advisory_xact_lock(hashtext(%s))",
                (f"focus_trial:save_once:{participant_id}:{record_id}",),
            )
            cur.execute(
                "SELECT id, kind, version, data, deleted, created_at, updated_at "
                "FROM focus_trial.records WHERE participant_id = %s::uuid AND id = %s",
                (participant_id, record_id),
            )
            existing = self._record(cur.fetchone())
            if existing is not None:
                return existing, False
            return self._save(cur, participant_id, kind, data, record_id, None), True

    def original_version(self, participant_id: str, record_id: str, version: int = 1) -> dict[str, Any] | None:
        with self.transaction() as cur:
            cur.execute(
                "SELECT record_id AS id, version, data, deleted, action, created_at "
                "FROM focus_trial.record_versions "
                "WHERE participant_id = %s::uuid AND record_id = %s AND version = %s",
                (participant_id, record_id, version),
            )
            row = cur.fetchone()
        if row is None:
            return None
        result = dict(row)
        if isinstance(result.get("created_at"), datetime):
            result["created_at"] = result["created_at"].isoformat()
        return result

    def delete_record(
        self, participant_id: str, kind: str, record_id: str, version: int,
    ) -> dict[str, Any]:
        """软删除并追加历史版本（私密区使用）。"""

        if kind not in ALLOWED_KINDS:
            raise StorageError("不支持的体验记录类型")
        with self.transaction() as cur:
            cur.execute(
                "SELECT id, kind, version, data, deleted, created_at, updated_at "
                "FROM focus_trial.records WHERE participant_id = %s::uuid AND id = %s FOR UPDATE",
                (participant_id, record_id),
            )
            old = cur.fetchone()
            if old is None or old["deleted"] or old["kind"] != kind:
                raise RecordMissing("记录不存在或已移入回收站")
            if version != old["version"]:
                raise VersionConflict("内容已更新，请刷新后再修改，避免覆盖其他版本")
            next_version = int(old["version"]) + 1
            cur.execute(
                "UPDATE focus_trial.records SET deleted = true, version = %s, updated_at = now() "
                "WHERE participant_id = %s::uuid AND id = %s "
                "RETURNING id, kind, version, data, deleted, created_at, updated_at",
                (next_version, participant_id, record_id),
            )
            row = cur.fetchone()
            cur.execute(
                "INSERT INTO focus_trial.record_versions(participant_id, record_id, version, data, "
                "deleted, action) VALUES (%s::uuid, %s, %s, %s, true, 'delete')",
                (participant_id, record_id, next_version, Json(row["data"])),
            )
        result = self._record(row)
        assert result is not None
        return result

    # ── 私密区口令元数据 ────────────────────────────────────────

    def get_vault(self, participant_id: str) -> dict[str, Any] | None:
        with self.transaction() as cur:
            cur.execute(
                "SELECT participant_id, salt, digest, created_at, updated_at "
                "FROM focus_trial.private_vaults WHERE participant_id = %s::uuid",
                (participant_id,),
            )
            row = cur.fetchone()
        if row is None:
            return None
        result = dict(row)
        result["participant_id"] = str(result["participant_id"])
        for key in ("created_at", "updated_at"):
            if isinstance(result.get(key), datetime):
                result[key] = result[key].isoformat()
        return result

    def create_vault(self, participant_id: str, salt: str, digest: str) -> bool:
        with self.transaction() as cur:
            cur.execute(
                "INSERT INTO focus_trial.private_vaults(participant_id, salt, digest) "
                "VALUES (%s::uuid, %s, %s) ON CONFLICT (participant_id) DO NOTHING "
                "RETURNING participant_id",
                (participant_id, salt, digest),
            )
            return cur.fetchone() is not None
