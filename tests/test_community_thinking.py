"""Community-only provider options do not change shared model configuration."""
import unittest
from unittest.mock import patch

from rag_tech_retriever.platform.community_answers import CommunityAnswers


class ThinkingPolicy(unittest.TestCase):
    def test_vendor_policy_is_explicit_bounded_and_connection_is_unchanged(self):
        for model, mode, expected in [
            ("deepseek-v4.1-flash", "disabled", {"type": "disabled"}),
            ("deepseek-flash", "disabled", {"type": "disabled"}),
            ("deepseek-v4-pro", "enabled", {"type": "enabled"}),
            ("deepseek-v4.1-flash", "provider", None),
            ("other-chat-model", "disabled", None),
            ("deepseek-v4.1-flash-unrecognized", "disabled", None),
        ]:
            with self.subTest(model=model, mode=mode):
                config = {"model": model}
                seen = []
                def send(given, payload, timeout, limit):
                    self.assertIs(given, config)  # noqa: B023
                    seen.append(payload)  # noqa: B023
                    return {"choices": [{"message": {"content": '[0]'}}]}
                engine = CommunityAnswers(lambda: config, 1, 1, 512, deepseek_thinking=mode)  # noqa: B023
                with patch("rag_tech_retriever.platform.community_answers.post_chat", side_effect=send):
                    result = engine.answer("核对", [{"id": "a", "version": 1, "title": "核对", "body": "逐条检查。"}])
                self.assertEqual(result["mode"], "ai_evidence")
                self.assertEqual(seen[0].get("thinking"), expected)
                self.assertEqual(seen[0]["max_tokens"], 512)
                self.assertEqual(config, {"model": model})

    def test_invalid_policy_and_existing_output_budget_bounds(self):
        for mode in ["false", "", None, "automatic"]:
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                CommunityAnswers(dict, 1, 1, deepseek_thinking=mode)
        for budget in [15, 4097]:
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                CommunityAnswers(dict, 1, 1, budget)
