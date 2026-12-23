#!/usr/bin/env python3
"""专注版体验邀请码管理（邀请制账号 + 独立 focus_trial 数据区）。

在服务器 release 目录加载运行环境后执行，例如：
  set -a; . /etc/shilie/preview.env; set +a
  .venv/bin/python scripts/focus_trial_admin.py create --label "体验成员A" --days 14
  .venv/bin/python scripts/focus_trial_admin.py list
  .venv/bin/python scripts/focus_trial_admin.py revoke <participant_id>
  .venv/bin/python scripts/focus_trial_admin.py rotate <participant_id>
  .venv/bin/python scripts/focus_trial_admin.py purge <participant_id>

邀请码只在 create/rotate 成功时输出一次；数据库只保存摘要。
首次使用前需由数据库管理员执行 src/rag_tech_retriever/platform/focus_trial.sql。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg2
from psycopg2.extras import RealDictCursor

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from rag_tech_retriever.platform import focus_trial


def _dsn() -> dict[str, Any]:
    required = ("POSTGRES_HOST", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD")
    missing = [key for key in required if not os.environ.get(key)]
    if missing:
        raise SystemExit("缺少数据库环境变量：" + ", ".join(missing) +
                         "。请先执行 set -a; . /etc/shilie/preview.env; set +a")
    return {
        "host": os.environ.get("POSTGRES_HOST", "127.0.0.1"),
        "port": int(os.environ.get("POSTGRES_PORT", "5432")),
        "dbname": os.environ["POSTGRES_DB"],
        "user": os.environ["POSTGRES_USER"],
        "password": os.environ["POSTGRES_PASSWORD"],
        "connect_timeout": 5,
    }


@contextmanager
def _transaction() -> Iterator[Any]:
    conn = psycopg2.connect(**_dsn())
    try:
        with conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
            yield cursor
    finally:
        conn.close()


def _plain(value: Any) -> Any:
    if isinstance(value, (datetime, UUID)):
        return str(value)
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _uuid(value: str) -> str:
    try:
        return str(UUID(value))
    except ValueError as exc:
        raise SystemExit("不是有效的体验账号 ID") from exc


def command_create(args: argparse.Namespace) -> dict[str, Any]:
    days = None if args.no_expiry else args.days
    if days is not None and days < 1:
        raise SystemExit("--days 必须 >= 1")
    store = focus_trial.FocusTrialStore(_transaction)
    return store.create_participant(args.label, days)


def command_list(_: argparse.Namespace) -> list[dict[str, Any]]:
    with _transaction() as cursor:
        cursor.execute(
            "SELECT p.id, p.label, p.created_at, p.expires_at, p.revoked_at, p.last_login_at, "
            "(SELECT count(*) FROM focus_trial.records r WHERE r.participant_id = p.id "
            " AND r.kind = 'plan' AND NOT r.deleted) AS plans, "
            "(SELECT count(*) FROM focus_trial.records r WHERE r.participant_id = p.id "
            " AND r.kind = 'wish' AND NOT r.deleted) AS wishes, "
            "(SELECT count(*) FROM focus_trial.records r WHERE r.participant_id = p.id "
            " AND r.kind = 'diary' AND NOT r.deleted) AS diaries, "
            "(SELECT count(*) FROM focus_trial.sessions s WHERE s.participant_id = p.id "
            " AND s.expires_at > now()) AS active_sessions "
            "FROM focus_trial.participants p ORDER BY p.created_at DESC"
        )
        return [_plain(dict(row)) for row in cursor.fetchall()]


def command_revoke(args: argparse.Namespace) -> dict[str, Any]:
    participant_id = _uuid(args.participant_id)
    with _transaction() as cursor:
        cursor.execute(
            "UPDATE focus_trial.participants SET revoked_at = COALESCE(revoked_at, now()) "
            "WHERE id = %s::uuid RETURNING id, label, revoked_at",
            (participant_id,),
        )
        row = cursor.fetchone()
        if row is None:
            raise SystemExit("体验账号不存在")
        cursor.execute(
            "DELETE FROM focus_trial.sessions WHERE participant_id = %s::uuid",
            (participant_id,),
        )
        return _plain({**dict(row), "sessions_deleted": cursor.rowcount})


def command_rotate(args: argparse.Namespace) -> dict[str, Any]:
    participant_id = _uuid(args.participant_id)
    code = focus_trial.generate_invite_code()
    if args.days < 0:
        raise SystemExit("--days 不能为负数（0 表示保持原到期时间）")
    days = None if args.days == 0 else args.days
    with _transaction() as cursor:
        cursor.execute(
            "UPDATE focus_trial.participants SET code_hash = %s, "
            "expires_at = CASE WHEN %s IS NULL THEN expires_at ELSE now() + make_interval(days => %s) END, "
            "revoked_at = NULL WHERE id = %s::uuid RETURNING id, label, expires_at",
            (focus_trial.invite_code_digest(focus_trial.normalize_invite_code(code)),
             days, days, participant_id),
        )
        row = cursor.fetchone()
        if row is None:
            raise SystemExit("体验账号不存在")
        cursor.execute(
            "DELETE FROM focus_trial.sessions WHERE participant_id = %s::uuid",
            (participant_id,),
        )
    return _plain({**dict(row), "code": code})


def command_purge(args: argparse.Namespace) -> dict[str, Any]:
    participant_id = _uuid(args.participant_id)
    with _transaction() as cursor:
        cursor.execute(
            "DELETE FROM focus_trial.participants WHERE id = %s::uuid RETURNING id, label",
            (participant_id,),
        )
        row = cursor.fetchone()
        if row is None:
            raise SystemExit("体验账号不存在")
        return _plain(dict(row))


def main() -> int:
    parser = argparse.ArgumentParser(description="专注版体验邀请码管理")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create", help="创建体验账号并输出一次性邀请码")
    create.add_argument("--label", default="", help="体验成员标签（仅管理员可见，最多 80 字）")
    create.add_argument("--days", type=int, default=14, help="邀请码有效天数（默认 14）")
    create.add_argument("--no-expiry", action="store_true", help="邀请码不过期（慎用）")
    create.set_defaults(handler=command_create)

    listing = sub.add_parser("list", help="列出体验账号与数据计数")
    listing.set_defaults(handler=command_list)

    revoke = sub.add_parser("revoke", help="撤销体验账号并踢掉其所有会话（数据保留）")
    revoke.add_argument("participant_id")
    revoke.set_defaults(handler=command_revoke)

    rotate = sub.add_parser("rotate", help="生成新邀请码并作废旧码/旧会话")
    rotate.add_argument("participant_id")
    rotate.add_argument("--days", type=int, default=14, help="新邀请码有效天数（默认 14；0 表示保持原到期时间）")
    rotate.set_defaults(handler=command_rotate)

    purge = sub.add_parser("purge", help="彻底删除体验账号及其全部数据")
    purge.add_argument("participant_id")
    purge.set_defaults(handler=command_purge)

    args = parser.parse_args()
    result = args.handler(args)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
