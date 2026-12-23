"""Citations contain adjacent original context without relaxing any source bounds."""
import json
import unittest
from unittest.mock import patch

from rag_tech_retriever.platform.community_answers import CommunityAnswers


class ContextPassages(unittest.TestCase):
    def setUp(self):
        self.engine = CommunityAnswers(lambda: {"model": "test"}, 1, 1)

    def capture(self, rows, question="名单如何生成通知？"):
        self.payload = None
        def provider(config, payload, *_):
            self.payload = json.loads(payload["messages"][1]["content"])
            return {"choices": [{"message": {"content": "[0]"}}]}
        with patch("rag_tech_retriever.platform.community_answers.post_chat", side_effect=provider):
            return self.engine.answer(question, rows, ("名单", "通知"))

    def test_adjacent_steps_remain_one_contiguous_quote(self):
        body = "把名单连接为数据源。\n在模板插入合并域。预览逐条核对。"
        row = {"id": "a", "title": "通知", "version": 3, "body": body}
        result = self.capture([row])
        self.assertEqual(result["evidence"][0], {**{k: row[k] for k in ("title", "version")},
                                              "post_id": "a", "quote": body})
        self.assertEqual(len(self.payload["sources"]), 1)

    def test_never_join_separate_paragraphs_and_preserve_bounds_and_round_robin(self):
        rows = [{"id": str(i), "title": "通知", "version": 1,
                 "body": ("名单通知。" + "甲" * 395 + "\n\n不相关记录。") * 60} for i in range(8)]
        result = self.capture(rows)
        excerpts = [quote for _, quote in self.payload["sources"]]
        self.assertLessEqual(len(excerpts), 40)
        self.assertTrue(all(0 < len(q) <= 360 and "\n\n" not in q for q in excerpts))
        self.assertEqual(len(excerpts), len(set(excerpts)))
        self.assertTrue(all(q in rows[0]["body"][:20000] for q in excerpts))
        self.assertLessEqual(sum(map(len, excerpts)), 8 * 1800)
        self.assertTrue(result["evidence"])
        # Identical text deduplicates globally; distinct sources remain fair.
        distinct = [dict(row, body=f"名单通知编号{i}。" * 80) for i, row in enumerate(rows)]
        self.capture(distinct)
        self.assertEqual([q.split("。")[0] for _, q in self.payload["sources"][:8]],
                         [f"名单通知编号{i}" for i in range(8)])

    def test_original_sentence_preview_unchanged_and_no_provider_call(self):
        body = "名单在本地。模板格式一样。"
        with patch("rag_tech_retriever.platform.community_answers.post_chat") as provider:
            result = self.engine.preview("名单", [{"id": "a", "title": "通知", "version": 1, "body": body}], ("名单",))
        provider.assert_not_called()
        self.assertEqual(result["evidence"][0]["quote"], "名单在本地。")
