"""Cited summary shape and revision-bound claim withdrawal; no provider traffic."""
import copy
import json
import unittest
from unittest.mock import patch

from rag_tech_retriever.platform.community_answers import CommunityAnswers
from rag_tech_retriever.platform.community_summary import parse_summary, retain_public_evidence


def evidence():
    return [dict(post_id=str(i), title='source'+str(i), version=1, quote='原文'+str(i)) for i in range(4)]  # noqa: C408


class SummaryContract(unittest.TestCase):
    def test_reordered_indexes_bind_only_server_quotes(self):
        value = {'summary': [{'text': '先整理名单。', 'citations': [2, 0, 2]},
                             {'text': '再预览检查。', 'citations': [0]}]}
        result = parse_summary(value, evidence())
        self.assertEqual(result['mode'], 'ai_summary')
        self.assertEqual([x['quote'] for x in result['evidence']], ['原文2', '原文0'])
        self.assertEqual([x['citations'] for x in result['summary']], [[0, 1], [1]])

    def test_invalid_claims_fail_closed(self):
        cases = [
            {'summary': {}, 'answer': 'forged'}, {'summary': 'bad'},
            {'summary': [{'text': 'x', 'citations': [True]}]},
            {'summary': [{'text': 'x', 'citations': [-1]}]},
            {'summary': [{'text': 'x', 'citations': [4]}]},
            {'summary': [{'text': 'x', 'citations': []}]},
            {'summary': [{'text': ' ', 'citations': [0]}]},
            {'summary': [{'text': 'x'*241, 'citations': [0]}]},
            {'summary': [{'text': '\0hidden', 'citations': [0]}]},
            {'summary': [{'text': 'see https://invented.invalid', 'citations': [0]}]},
            {'summary': [{'text': 'x', 'citations': [0], 'quote': 'forged'}]},
            {'summary': [{'text': 'x', 'citations': [0]}]*4},
            {'summary': [{'text': 'x', 'citations': [0, 1, 2]}, {'text': 'y', 'citations': [3]}]},
        ]
        for value in cases:
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_summary(value, evidence())

    def test_empty_summary_is_abstention_not_an_answer(self):
        self.assertEqual(parse_summary({'summary': []}, evidence())['mode'], 'no_evidence')

    def test_one_missing_support_drops_entire_multi_source_claim(self):
        result = parse_summary({'summary': [{'text': '需要两份资料才支持的结论。', 'citations': [0, 1]},
                                          {'text': '独立结论。', 'citations': [2]}]}, evidence())
        before = copy.deepcopy(result)
        checked = retain_public_evidence(result, {('1', 1), ('2', 1)})
        self.assertEqual(checked['summary'], [{'text': '独立结论。', 'citations': [1]}])
        self.assertEqual(checked['reason_code'], 'summary_source_changed')
        self.assertEqual(result, before)

    def test_all_claims_lost_but_one_quote_remains_is_not_ai_summary(self):
        result = parse_summary({'summary': [{'text': '结合结论。', 'citations': [0, 1]}]}, evidence())
        checked = retain_public_evidence(result, {('1', 1)})
        self.assertEqual(checked['mode'], 'keyword')
        self.assertNotIn('summary', checked)
        self.assertEqual(checked['evidence'][0]['quote'], '原文1')

    def test_revised_or_withdrawn_all_sources_remove_all_generated_text(self):
        result = parse_summary({'summary': [{'text': '旧总结。', 'citations': [0]}]}, evidence())
        for live in (set(), {('0', 2)}):
            checked = retain_public_evidence(result, live)
            self.assertEqual(checked['reason_code'], 'source_changed')
            self.assertEqual(checked['evidence'], [])
            self.assertNotIn('summary', checked)

    def test_live_references_keep_summary_and_legacy_quotes_keep_their_mode(self):
        result = parse_summary({'summary': [{'text': '仍有效。', 'citations': [0]}]}, evidence())
        self.assertEqual(retain_public_evidence(result, {('0', 1)}), result)
        legacy = {'mode': 'ai_evidence', 'evidence': evidence()[:1]}
        self.assertEqual(retain_public_evidence(legacy, {('0', 1)}), legacy)

    def test_engine_summary_cache_is_isolated_and_revision_bound(self):
        engine = CommunityAnswers(lambda: {'model': 'test'}, 1, 1)
        data = [dict(id='0', title='source', body='原始资料。', version=1)]  # noqa: C408
        reply = {'choices': [{'message': {'content': json.dumps({'summary': [{'text': '整理结论。', 'citations': [0]}]})}}]}
        with patch('rag_tech_retriever.platform.community_answers.post_chat', return_value=reply) as provider:
            first = engine.answer('问题', data)
            self.assertEqual(first['mode'], 'ai_summary')
            first['summary'].clear()
            self.assertTrue(engine.answer('问题', data)['summary'])
            self.assertEqual(provider.call_count, 1)
            data[0]['version'] = 2
            self.assertEqual(engine.answer('问题', data)['evidence'][0]['version'], 2)
            self.assertEqual(provider.call_count, 2)

    def test_invalid_summary_does_not_leak_model_text_or_lose_raw_fallback(self):
        engine = CommunityAnswers(lambda: {'model': 'test'}, 1, 1)
        reply = {'choices': [{'message': {'content': '{"summary":[{"text":"forged","citations":[true]}]}'}}]}
        with patch('rag_tech_retriever.platform.community_answers.post_chat', return_value=reply):
            result = engine.answer('问题', [dict(id='0', title='source', body='真实原文。', version=1)])  # noqa: C408
        self.assertEqual(result['mode'], 'keyword')
        self.assertEqual(result['reason_code'], 'summary_citations')
        self.assertNotIn('forged', repr(result))


if __name__ == '__main__':
    unittest.main()
