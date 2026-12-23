"""Wiring and admission contracts, not a substitute for real support UI/PG tests."""
import unittest
from pathlib import Path
from typing import get_args
from uuid import uuid4

from pydantic import ValidationError

from rag_tech_retriever.api.routes.community_help import SupportDecision
from rag_tech_retriever.platform.community_migrations import MIGRATIONS, psql_script

ROOT=Path(__file__).resolve().parents[1]


class SupportContracts(unittest.TestCase):
    def test_route_title_nav_and_renderer_are_all_wired(self):
        router=(ROOT/'shilie/src/community/main.ts').read_text(encoding='utf-8')
        app=(ROOT/'shilie/src/community/App.vue').read_text(encoding='utf-8')
        self.assertIn('path:"/support/access",name:"support-access"',router)
        self.assertIn('import("./SupportAccessView.vue")',router)
        self.assertIn('"support-access":"支持授权"',app)
        self.assertIn("'support-access'].includes(name)",app)
        line=next(line for line in app.splitlines() if 'to="/support/access"' in line)
        self.assertIn("session.role==='moderator'",line)

    def test_permission_payload_cannot_silently_add_new_scopes(self):
        self.assertEqual(set(get_args(SupportDecision.model_fields['permission'].annotation)),{'read','resolve','files','resolve_files'})
        payload={'request_id':str(uuid4()),'expected_version':3,'approve':True,'permission':'read','reason':'test'}
        for changed in [{'permission':'all'},{'can_files':True},{'approve':'yes'}]:
            with self.subTest(changed=changed),self.assertRaises(ValidationError):
                SupportDecision(**{**payload,**changed})

    def test_metadata_migration_is_additive_and_not_a_private_read_grant(self):
        self.assertEqual(MIGRATIONS[30],'community_support_queue_metadata.sql')
        script=psql_script()
        source=(ROOT/'src/rag_tech_retriever/platform/community_support_queue_metadata.sql').read_text(encoding='utf-8')
        self.assertIn('community.help_support_queue_metadata',script)
        self.assertIn("m.role='moderator'",source)
        self.assertIn('actor NOT IN(c.requester_id,c.helper_id)',source)
        self.assertIn('g.support_id=actor AND g.can_read AND g.expires_at>statement_timestamp()',source)
        for word in ['private_context','help_messages','help_file_content','CREATE OR REPLACE FUNCTION community.help_support_command']:
            self.assertNotIn(word,source)

    def test_sensitive_drafts_not_persisted_and_scopes_not_auto_checked(self):
        view=(ROOT/'shilie/src/community/SupportAccessView.vue').read_text(encoding='utf-8')
        self.assertIn('allowRead=ref(false),allowResolve=ref(false),allowFiles=ref(false)',view)
        self.assertIn('watch([identity,()=>session.role]',view)
        self.assertIn('onBeforeRouteLeave(leave)',view)
        for unsafe in ['localStorage','sessionStorage','v-html','console.log']:
            self.assertNotIn(unsafe,view)


if __name__=='__main__':unittest.main()
