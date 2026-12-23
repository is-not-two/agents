"""Content admission policy tests; no network or database access."""
import json
import unittest
from pathlib import Path

from rag_tech_retriever.domains.community_policy import ContentPolicy, PolicyError, normalize


def policy(rules=None, **extra):
    return ContentPolicy.from_mapping({"version":"test-v1","max_chars":20000,"rules":[] if rules is None else rules,**extra})


class ContentPolicyTests(unittest.TestCase):
    def test_normal_question_goes_public(self):
        result = policy().evaluate("Excel 求和公式哪里写错了？")
        self.assertEqual(result.action, "allow")
        self.assertEqual(result.rule_ids, ())

    def test_nfkc_casefold_and_invisible_characters(self):
        self.assertEqual(normalize("ＳＰＡＭ\u200b\ufeff"), "spam")
        p=policy([{"id":"b1","action":"block","mode":"word","terms":["spam"]}])
        self.assertEqual(p.evaluate("ＳＰＡＭ\u200b").action,"block")
        self.assertEqual(p.evaluate("spammer 是什么意思").action,"allow")

    def test_chinese_phrase_and_non_contiguous_are_not_same(self):
        p=policy([{"id":"b1","action":"block","mode":"phrase","terms":["出售银行卡"]}])
        self.assertEqual(p.evaluate("出售银行卡").action,"block")
        self.assertEqual(p.evaluate("银行卡余额怎么导出").action,"allow")

    def test_review_and_block_precedence(self):
        p=policy([{"id":"r1","action":"review","mode":"phrase","terms":["加微信"]},
                  {"id":"b1","action":"block","mode":"phrase","terms":["出售银行卡"]}])
        result=p.evaluate("加微信，出售银行卡")
        self.assertEqual((result.action,result.rule_ids),("block",("b1","r1")))

    def test_context_downgrades_to_review_not_allow(self):
        p=policy([{"id":"b1","action":"block","mode":"phrase","terms":["出售银行卡"],"review_context":["举报"]}])
        self.assertEqual(p.evaluate("怎样举报出售银行卡的广告").action,"review")
        self.assertEqual(p.evaluate("举报 出售银行卡").action,"review")

    def test_all_terms_require_all(self):
        p=policy([{"id":"a1","action":"review","mode":"phrase","terms":["账号","出售"],"match":"all"}])
        self.assertEqual(p.evaluate("账号登录失败").action,"allow")
        self.assertEqual(p.evaluate("出售账号").action,"review")

    def test_control_characters_and_empty_input(self):
        for body in ["", " \n\t", "\u200b", "bad\x00body", "abc\x01", "bad\ud800body"]:
            with self.subTest(body=repr(body)),self.assertRaises(PolicyError):policy().evaluate(body)

    def test_length_limit_applies_before_normalization(self):
        with self.assertRaises(PolicyError):policy(max_chars=5).evaluate("\u200b"*100)

    def test_unknown_fields_invalid_actions_and_regex_not_supported(self):
        for rule in [
            {"id":"bad","action":"allow","mode":"phrase","terms":["x"]},
            {"id":"bad","action":"block","mode":"regex","terms":["(a+)+$"]},
            {"id":"bad","action":"block","mode":"phrase","terms":[""]},
            {"id":"bad","action":"block","mode":"word","terms":["中文"]},
            {"id":"bad","action":"block","mode":"phrase","terms":["x"],"typo":True}]:
            with self.subTest(rule=rule),self.assertRaises(PolicyError):policy([rule])

    def test_duplicate_rules_and_bad_configuration(self):
        r={"id":"same","action":"block","mode":"phrase","terms":["x"]}
        with self.assertRaises(PolicyError):policy([r,r])
        for extra in [{"max_chars":True},{"version":""},{"rules":{}},{"ignored":1}]:
            with self.subTest(extra=extra),self.assertRaises(PolicyError):policy(**extra)

    def test_immutable_decision_and_stable_config_digest(self):
        p=policy();a=p.evaluate("普通问题")
        self.assertEqual(a.policy_version,"test-v1")
        self.assertEqual(len(a.policy_digest),64)
        self.assertEqual(a.policy_digest,policy().evaluate("其他问题").policy_digest)
        self.assertNotEqual(a.policy_digest,policy(version="test-v2").evaluate("普通问题").policy_digest)
        with self.assertRaises(AttributeError):a.action="block"

    def test_committed_config_is_valid(self):
        p=ContentPolicy.from_mapping(json.loads((Path(__file__).parents[1]/"config/community-content.json").read_text(encoding="utf8")))
        self.assertEqual(p.evaluate("如何在Excel合并多个工作表").action,"allow")
        self.assertEqual(p.evaluate("如何举报出售银行卡的广告").action,"review")


if __name__=="__main__":unittest.main()
