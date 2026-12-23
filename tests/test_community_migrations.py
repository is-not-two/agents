"""Packaged community migration plan contracts. No database required."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from rag_tech_retriever.platform.community_migrations import MIGRATIONS, psql_script


class MigrationContract(unittest.TestCase):
    def test_explicit_ci_target_keeps_exact_name_and_preview_port_guard(self):
        script=psql_script(test_database="shilie_ci_a0123456789f")
        self.assertIn("current_database() <> 'shilie_ci_a0123456789f'",script)
        self.assertIn("current_setting('port') <> '55433'",script)
        for name in ("postgres","shilie","shilie_preview_20261104","shilie_ci_bad","shilie_ci_0123456789ab';DROP DATABASE x;--"):
            with self.assertRaises(ValueError):psql_script(test_database=name)

    def test_all_resources_exist_and_have_single_ordered_markers(self):
        script=psql_script()
        # 24→25：第 24 步补私有协作附件，第 25 步补请求级通知。
        # 25→26：第 26 步补社区成员治理与审计。
        self.assertEqual(len(MIGRATIONS),34)
        self.assertEqual(MIGRATIONS[33],"community_reputation.sql")
        self.assertEqual(MIGRATIONS[32],"community_help_history.sql")
        self.assertEqual(MIGRATIONS[31],"community_admin_console.sql")
        self.assertEqual(MIGRATIONS[30],"community_support_queue_metadata.sql")
        self.assertEqual(MIGRATIONS[29],"community_content_policy.sql")
        self.assertEqual(MIGRATIONS[28],"community_help_file_access.sql")
        self.assertEqual(MIGRATIONS[27],"community_attachment_shared_budget.sql")
        self.assertEqual(MIGRATIONS[26],"community_help_file_guard.sql")
        self.assertEqual(MIGRATIONS[18],"community_questions.sql")
        self.assertEqual(MIGRATIONS[19],"community_question_replies.sql")
        self.assertEqual(MIGRATIONS[20],"community_help_requests.sql")
        self.assertEqual(MIGRATIONS[21],"community_help_work.sql")
        self.assertEqual(MIGRATIONS[22],"community_help_notices.sql")
        self.assertEqual(MIGRATIONS[23],"community_help_files.sql")
        self.assertEqual(MIGRATIONS[24],"community_help_request_notices.sql")
        self.assertEqual(MIGRATIONS[25],"community_member_admin.sql")
        self.assertIn("community.help_files",script)
        self.assertIn("community.submit_question(",script)
        self.assertIn("No SELECT on raw questions",script)
        positions=[script.index("-- "+name) for name in MIGRATIONS]
        self.assertEqual(positions,sorted(positions))
        for name in MIGRATIONS:self.assertEqual(script.count("-- "+name),1)

    def test_preview_guard_precedes_any_schema_writes(self):
        script=psql_script()
        self.assertTrue(script.startswith(chr(92)+"set ON_ERROR_STOP on"))
        self.assertLess(script.index("current_database()"),script.index("CREATE SCHEMA"))
        self.assertIn("'shilie_preview_20261104'",script)
        self.assertIn("current_setting('port') <> '55433'",script)

    def test_dependency_order_protects_published_search_and_private_review_defaults(self):
        script=psql_script()
        self.assertLess(MIGRATIONS.index("community_search.sql"),MIGRATIONS.index("community_search_rank.sql"))
        self.assertLess(MIGRATIONS.index("community_attachment_storage.sql"),MIGRATIONS.index("community_scan_permissions.sql"))
        self.assertIn("rationale_public boolean NOT NULL DEFAULT false",script)
        self.assertIn("security_barrier=true",script)
        self.assertLess(MIGRATIONS.index('community_attachment_admission.sql'),MIGRATIONS.index('community_attachment_reservation.sql'))

    def test_tencent_profile_has_exact_new_database_port_and_role(self):
        script=psql_script(target="tencent")
        self.assertIn("current_database() <> 'shilie_full_20261125'",script)
        self.assertIn("current_setting('port') <> '5433'",script)
        self.assertIn("rolname='shilie_app'",script)
        self.assertNotIn("TO shilie_pvapp",script)
        self.assertLess(script.index("current_database()"),script.index("CREATE SCHEMA"))
        self.assertIn("community_invite_idempotency.sql",script)

    def test_target_and_ci_overrides_cannot_bypass_guard(self):
        for target in ("production","shilie_full_20261125","tencent';DROP DATABASE x;--"):
            with self.assertRaises(ValueError):psql_script(target=target)
        with self.assertRaises(ValueError):psql_script(target="tencent",test_database="shilie_ci_a0123456789f")

if __name__=="__main__":unittest.main()
