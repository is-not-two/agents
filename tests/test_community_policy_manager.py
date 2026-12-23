"""Policy provenance, fail-closed reads and publication input checks without a database."""
import json
import unittest
from contextlib import contextmanager
from unittest.mock import Mock

from pydantic import ValidationError

from rag_tech_retriever.api.routes.community_policy_admin import PolicyPublication
from rag_tech_retriever.domains.community_policy import ContentPolicy, PolicyError
from rag_tech_retriever.platform.community_policy_loader import PolicyUnavailable
from rag_tech_retriever.platform.community_policy_manager import PolicyManager, canonical, document


class PolicyManagerTests(unittest.TestCase):
    def setUp(self):
        self.value = {'version':'v1', 'max_chars':20000, 'rules':[
            {'id':'test', 'action':'review', 'mode':'phrase', 'terms':['ＡＢＣ']}]}
        self.policy = ContentPolicy.from_mapping(self.value)
        self.cursor = Mock()
        self.fallback = Mock(return_value=self.policy)

        @contextmanager
        def transaction():
            yield self.cursor
        self.manager = PolicyManager(transaction, self.fallback)

    def test_source_and_digest_preserved_not_reconstructed_from_normalized_terms(self):
        self.assertEqual(document(self.policy), self.value)
        self.assertEqual(self.policy.rules[0].terms, ('abc',))
        self.assertEqual(ContentPolicy.from_mapping(document(self.policy)).digest, self.policy.digest)

    def test_document_copy_does_not_mutate_snapshot(self):
        copy = document(self.policy)
        copy['rules'][0]['terms'].append('changed')
        self.assertEqual(document(self.policy), self.value)

    def test_no_managed_head_uses_file(self):
        self.cursor.fetchone.return_value = None
        self.assertIs(self.manager.current(), self.policy)

    def test_database_head_is_immediately_effective_without_file_access(self):
        self.cursor.fetchone.return_value = {'document':canonical(self.value),'digest':self.policy.digest}
        self.assertEqual(self.manager.current().digest, self.policy.digest)
        self.fallback.assert_not_called()

    def test_database_failure_does_not_fall_back_to_file(self):
        self.cursor.execute.side_effect = RuntimeError('database unavailable')
        with self.assertRaises(PolicyUnavailable):
            self.manager.current()
        self.fallback.assert_not_called()

    def test_invalid_or_tampered_stored_policy_fails_closed(self):
        for row in [{'document':'{','digest':self.policy.digest},
                    {'document':canonical(self.value),'digest':'0'*64}]:
            self.cursor.fetchone.return_value = row
            with self.subTest(row=row), self.assertRaises(PolicyUnavailable):
                self.manager.current()
        self.fallback.assert_not_called()

    def test_canonical_round_trip_is_exact(self):
        self.assertEqual(ContentPolicy.from_mapping(json.loads(canonical(self.value))).digest, self.policy.digest)

    def test_invalid_rules_cannot_be_published(self):
        for value in [{**self.value,'rules':[{'id':'bad','action':'allow','mode':'phrase','terms':['x']}]},
                      {**self.value,'max_chars':True}, {**self.value,'version':'two words'}]:
            with self.subTest(value=value), self.assertRaises(PolicyError):
                canonical(value)

    def test_publication_rejects_unknown_fields_and_unbound_version(self):
        payload={'request_id':'00000000-0000-0000-0000-000000000001','expected_revision':0,
                 'expected_digest':self.policy.digest,'policy':self.value,'reason':'test'}
        for extra in [{'unexpected':True}, {'expected_revision':-1}, {'expected_digest':'invalid'}]:
            with self.subTest(extra=extra), self.assertRaises(ValidationError):
                PolicyPublication(**{**payload,**extra})


if __name__ == '__main__':
    unittest.main()
