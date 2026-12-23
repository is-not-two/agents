"""请求级通知的契约：表结构、列表合并与收件人规则。纯逻辑，不连库。

真实事务行为由 8771 一次性协作验收覆盖（见 acceptance-8771/EVIDENCE.md 第 12 节）。
"""

import unittest

from rag_tech_retriever.platform.community_migrations import psql_script

REQUEST_KINDS = ("apply", "update_application", "withdraw", "review", "close")


class NotificationSchema(unittest.TestCase):
    def setUp(self):
        self.script = psql_script()

    def test_request_event_column_and_single_event_check(self):
        self.assertIn("ADD COLUMN IF NOT EXISTS request_event_id bigint", self.script)
        self.assertIn("ALTER COLUMN event_id DROP NOT NULL", self.script)
        self.assertIn("help_notification_one_event", self.script)
        # 恰好一个事件来源，避免同一条通知挂两种来源
        # 三个来源（case 事件 / 请求事件 / 直接通知）恰有一个
        self.assertIn("CHECK (num_nonnulls(event_id,request_event_id,request_id)=1)", self.script)

    def test_partial_unique_indexes_on_both_sources(self):
        self.assertIn("CREATE UNIQUE INDEX IF NOT EXISTS help_notification_request_event", self.script)
        self.assertIn("WHERE request_event_id IS NOT NULL", self.script)

    def test_list_merges_case_and_request_events(self):
        self.assertIn("UNION ALL", self.script)
        self.assertIn("JOIN community.help_request_events e ON e.id=n.request_event_id", self.script)
        self.assertIn("JOIN community.help_case_events e ON e.id=n.event_id", self.script)
        # 列表要能跳到需求详情，所以返回 request_id
        self.assertIn("RETURNS TABLE(id bigint,case_id uuid,request_id uuid,kind text", self.script)

    def test_recipient_rules_cover_request_events(self):
        for kind in REQUEST_KINDS:
            self.assertIn(f"''{kind}''", self.script, kind)
        # 申请类事件通知需求作者；关闭事件通知申请者
        self.assertIn("VALUES(request_event_id,h.requester_id) ON CONFLICT DO NOTHING", self.script)
        self.assertIn("SELECT request_event_id,p.applicant_id FROM community.help_applications p", self.script)

    def test_replacement_is_guarded_and_idempotent(self):
        self.assertIn("Unexpected help_command definition;refuse partial replacement", self.script)
        self.assertIn("Replacement incomplete;refuse to install", self.script)
        self.assertIn("RETURNING id INTO request_event_id", self.script)

    def test_case_level_selection_already_notifies_helper(self):
        # selected 走 case 事件，不应在请求级重复通知
        self.assertNotIn("''select'',''close''", self.script)
