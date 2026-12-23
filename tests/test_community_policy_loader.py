"""Actual temporary file reload checks; no database, server or model traffic."""
import json
import tempfile
import unittest
from pathlib import Path

from rag_tech_retriever.platform.community_policy_loader import PolicyProvider, PolicyUnavailable


class PolicyLoaderTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.path=Path(self.tmp.name)/"policy.json"
        self.addCleanup(self.tmp.cleanup)
        self.provider=PolicyProvider(self.path,refresh_seconds=0)

    def write(self,version="v1",rules=None):
        self.path.write_text(json.dumps({"version":version,"max_chars":20000,"rules":[] if rules is None else rules}),encoding="utf8")

    def test_missing_and_malformed_file_fail_closed(self):
        for data in [None,"{",'{"version":"v1","version":"v2"}',"[1,2]"]:
            with self.subTest(data=data):
                if data is not None:self.path.write_text(data,encoding="utf8")
                with self.assertRaises(PolicyUnavailable):self.provider.get()

    def test_bad_update_is_not_silently_ignored(self):
        self.write();old=self.provider.get()
        self.path.write_text("broken",encoding="utf8")
        with self.assertRaises(PolicyUnavailable):self.provider.get()
        self.assertEqual(old.evaluate("普通问题").action,"allow")
        self.write("v2")
        self.assertEqual(self.provider.get().version,"v2")

    def test_changing_config_requires_version_change(self):
        self.write();self.provider.get()
        rule={"id":"hold","mode":"phrase","action":"review","terms":["spam"]}
        self.write(rules=[rule])
        with self.assertRaises(PolicyUnavailable):self.provider.get()
        self.write("v2",[rule])
        self.assertEqual(self.provider.get().evaluate("spam").action,"review")

    def test_file_size_bound(self):
        self.path.write_bytes(b" "*262145)
        with self.assertRaises(PolicyUnavailable):self.provider.get()

    def test_no_rule_state_leaks_from_mutable_source(self):
        self.write();a=self.provider.get();b=self.provider.get()
        self.assertEqual(a.digest,b.digest)
        self.assertIsInstance(a.rules,tuple)

    def test_negative_reload_interval_is_rejected(self):
        with self.assertRaises(ValueError):PolicyProvider(self.path,refresh_seconds=-1)


if __name__=="__main__":unittest.main()
