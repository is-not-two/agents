"""社区成员治理契约：状态列、审计表、权限矩阵、登录拦截与命令参数。纯逻辑，不连库。

真实事务行为由 8771 一次性验收覆盖（见 acceptance-8771/EVIDENCE.md 第 13 节）。
"""

import pathlib
import unittest

from rag_tech_retriever.platform.community_migrations import MIGRATIONS, psql_script

ROOT = pathlib.Path(__file__).resolve().parents[1]


class Schema(unittest.TestCase):
    def setUp(self):
        self.script = psql_script()

    def test_step_is_registered_last(self):
        self.assertEqual(MIGRATIONS[25], "community_member_admin.sql")
        self.assertIn("-- community_member_admin.sql", self.script)

    def test_member_columns_and_status_constraint(self):
        for fragment in (
            "ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'active'",
            "ADD COLUMN IF NOT EXISTS status_reason text NOT NULL DEFAULT ''",
            "ADD COLUMN IF NOT EXISTS version integer NOT NULL DEFAULT 1",
            "member_status_valid",
            "CHECK (status IN ('active','suspended'))",
        ):
            self.assertIn(fragment, self.script, fragment)

    def test_audit_and_idempotency_tables(self):
        for fragment in (
            "CREATE TABLE IF NOT EXISTS community.member_audit",
            "CHECK(action IN ('suspend','restore','set_role','revoke_sessions'))",
            "CREATE TABLE IF NOT EXISTS community.member_admin_operations",
            "PRIMARY KEY(actor_id,request_key)",
        ):
            self.assertIn(fragment, self.script, fragment)

    def test_governance_guards_are_explicit(self):
        # 不能治理自己、不能动 owner、最后一位管理员不可停用/降级、版本 CAS
        self.assertIn("cannot govern yourself", self.script)
        self.assertIn("owner identity is not governable", self.script)
        self.assertIn("last moderator", self.script)
        self.assertIn("stale member", self.script)

    def test_suspension_revokes_sessions_and_blocks_login(self):
        self.assertIn("DELETE FROM community.sessions WHERE member_id=t.id", self.script)
        self.assertIn("outcome:='suspended'", self.script)
        # 补发邀请也不能绕过停用
        self.assertIn("AND m.role='member' AND m.status='active' FOR NO KEY UPDATE", self.script)

    def test_app_role_can_only_reach_functions(self):
        self.assertIn("REVOKE ALL ON community.member_audit,community.member_admin_operations FROM PUBLIC", self.script)
        for name in ("member_admin_command", "member_admin_page", "member_audit_page", "member_login"):
            self.assertIn(f"GRANT EXECUTE ON FUNCTION community.{name}", self.script, name)


class ApiSurface(unittest.TestCase):
    def test_routes_and_guard(self):
        routes = (ROOT / "src/rag_tech_retriever/api/routes/community.py").read_text(encoding="utf8")
        for path in ('"/admin/members"', '"/admin/members/{member_id}/commands"', '"/admin/audit"'):
            self.assertIn(path, routes, path)
        self.assertIn("class MemberCommand(BaseModel):", routes)
        self.assertIn('Literal["suspend","restore","set_role","revoke_sessions"]', routes)
        main = (ROOT / "src/rag_tech_retriever/api/main.py").read_text(encoding="utf8")
        # 治理路由走社区会话域：前缀放行，授权由数据库函数决定
        self.assertIn('request.url.path.startswith("/api/community/admin/")', main)

    def test_login_uses_member_login_function(self):
        routes = (ROOT / "src/rag_tech_retriever/api/routes/community.py").read_text(encoding="utf8")
        self.assertIn("community.member_login(%s,%s,%s)", routes)
        self.assertIn("该账号已停用", routes)


if __name__ == "__main__":
    unittest.main()
