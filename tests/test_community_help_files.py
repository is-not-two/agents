"""私有协作附件的契约：SQL 门禁、路由白名单与放行口径。纯逻辑，不连库。

真实事务行为由 8771 一次性协作验收覆盖（输出见 acceptance-8771/EVIDENCE.md 第 11 节）。
"""

import unittest

from rag_tech_retriever.api.routes.community_help import create_router, public_help_endpoint
from rag_tech_retriever.platform.community_migrations import MIGRATIONS, psql_script

CASE = "11111111-1111-1111-1111-111111111111"
FILE = "22222222-2222-2222-2222-222222222222"


class RouteWhitelist(unittest.TestCase):
    def test_case_file_routes_are_public_entries(self):
        root = "/api/community/"
        self.assertTrue(public_help_endpoint("GET", root + f"cases/{CASE}/files"))
        self.assertTrue(public_help_endpoint("POST", root + f"cases/{CASE}/files"))
        self.assertTrue(public_help_endpoint("GET", root + f"cases/{CASE}/files/{FILE}"))
        self.assertTrue(public_help_endpoint("POST", root + f"cases/{CASE}/files/{FILE}/remove"))

    def test_other_methods_and_shapes_stay_closed(self):
        root = "/api/community/"
        self.assertFalse(public_help_endpoint("DELETE", root + f"cases/{CASE}/files"))
        self.assertFalse(public_help_endpoint("PUT", root + f"cases/{CASE}/files/{FILE}"))
        self.assertFalse(public_help_endpoint("GET", root + f"cases/{CASE}/files/{FILE}/remove"))
        self.assertFalse(public_help_endpoint("GET", root + "cases/nope/files"))
        self.assertFalse(public_help_endpoint("POST", root + f"cases/{CASE}/files/{FILE}/extra"))


class MigrationContents(unittest.TestCase):
    def setUp(self):
        self.script = psql_script()

    def test_step_is_registered_last(self):
        self.assertEqual(MIGRATIONS[23], "community_help_files.sql")
        self.assertEqual(MIGRATIONS[25], "community_member_admin.sql")
        self.assertIn("-- community_help_files.sql", self.script)

    def test_tables_and_functions_exist(self):
        for fragment in (
            "CREATE TABLE IF NOT EXISTS community.help_files",
            "CREATE TABLE IF NOT EXISTS community.help_file_content",
            "FUNCTION community.add_help_file_once",
            "FUNCTION community.remove_help_file_once",
            "FUNCTION community.help_files_page",
            "FUNCTION community.help_file_for_download",
        ):
            self.assertIn(fragment, self.script, fragment)

    def test_release_gate_is_explicit(self):
        # 默认 clean 才放行；structural 是显式口径，且必须同时接受 unscanned
        self.assertIn("coalesce(nullif(current_setting('shilie.attachment_release',true),''),'clean')", self.script)
        # 下载侧口径（函数体原文）
        self.assertIn("target.scan_state='clean' OR (target.scan_state='unscanned'", self.script)
        # 交付绑定侧口径（DO 块内，引号已转义）
        self.assertIn("f.scan_state=''clean'' OR(f.scan_state=''unscanned''", self.script)
        self.assertIn("release_mode NOT IN ('clean','structural')", self.script)

    def test_delivery_gate_replacement_is_guarded(self):
        # 定点替换必须带结构断言，避免把 help_case_command 换成坏函数。
        # DO 块里的字符串用 '' 转义，因此断言按 SQL 原文匹配。
        self.assertIn("Unexpected help_case_command definition;refuse partial replacement", self.script)
        self.assertIn("file not ready for delivery", self.script)
        self.assertIn("count_files integer;", self.script)
        self.assertIn("jsonb_array_length(payload->''file_ids'')>3", self.script)

    def test_scanner_role_can_only_touch_scan_state(self):
        self.assertIn("GRANT SELECT(id,case_id,scan_state,bytes) ON community.help_files", self.script)
        self.assertIn("GRANT UPDATE(scan_state) ON community.help_files", self.script)
        self.assertNotIn("GRANT SELECT ON community.help_files TO", self.script)
        self.assertNotIn("GRANT SELECT ON community.help_file_content TO shilie_pvapp", self.script)


class RouterArguments(unittest.TestCase):
    def build(self, **kwargs):
        def never(*_args, **_kwargs):  # pragma: no cover - 只验参数校验
            raise AssertionError("不应触达数据库")

        return create_router(never, same_origin=never, session_key=never, optional_key=never,
                             validate_actor=never, policy=never, **kwargs)

    def test_defaults_are_fail_closed(self):
        self.build()  # 默认不抛错
        with self.assertRaises(ValueError):
            self.build(attachment_release="unscanned")
        with self.assertRaises(ValueError):
            self.build(attachment_member_bytes=1024)
        with self.assertRaises(ValueError):
            self.build(attachment_total_bytes=1024)

    def test_structural_mode_is_accepted(self):
        self.build(attachment_release="structural")


if __name__ == "__main__":
    unittest.main()
