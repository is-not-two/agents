"""Acceptance probe must reject wrong evidence, not turn graceful failures into passes."""
import importlib.util
import unittest
from pathlib import Path

from rag_tech_retriever.platform.community_summary import parse_summary

path=Path(__file__).resolve().parents[1]/'output/community-vue/sustained_newhost.py'
spec=importlib.util.spec_from_file_location('community_endurance_probe',path)
probe=importlib.util.module_from_spec(spec);spec.loader.exec_module(probe)


class EnduranceContracts(unittest.TestCase):
    def value(self):
        return parse_summary({'summary':[{'text':'summary','citations':[0]}]},
                             [{'post_id':'fixture','version':1,'quote':probe.QUESTIONS[0][1]}])

    def test_real_excerpt_version_and_summary_indexes_required(self):
        expected=probe.QUESTIONS[0][1];probe.validate_ai(self.value(),expected,{'fixture'})
        for patch in ({'post_id':'outsider'},{'version':2},{'version':True},{'quote':''},{'quote':'fabricated'}):
            value=self.value();value['evidence'][0].update(patch)
            with self.subTest(patch=patch),self.assertRaises(AssertionError):probe.validate_ai(value,expected,{'fixture'})
        for indexes in ([],[-1],[1],[True]):
            value=self.value();value['summary'][0]['citations']=indexes
            with self.subTest(indexes=indexes),self.assertRaises(AssertionError):probe.validate_ai(value,expected,{'fixture'})

    def test_busy_is_separate_reason_not_a_generated_answer(self):
        value=self.value();value.update(mode='keyword',reason_code='model_busy')
        probe.validate_ai(value,probe.QUESTIONS[0][1],{'fixture'})
        value.pop('reason_code')
        with self.assertRaises(AssertionError):probe.validate_ai(value,probe.QUESTIONS[0][1],{'fixture'})

    def test_percentile_and_window_counts_are_not_empty_passes(self):
        self.assertIsNone(probe.percentile([]));self.assertEqual(probe.percentile(list(range(1,101))),95)
        cohort=probe.Cohort(300,'fixture',[],[],[])
        self.assertEqual(len(cohort.report()['windows']),5)
        self.assertTrue(all(row['ordinary_p95_ms'] is None for row in cohort.report()['windows']))
        self.assertEqual(cohort.report()['participants'],0)

    def test_latency_failure_is_not_removed_from_diagnostic_report(self):
        cohort=probe.Cohort(300,'fixture',[],[],[])
        cohort.latency_failures.append('cold P95 exceeds1500ms')
        self.assertEqual(cohort.report()['latency_failures'],['cold P95 exceeds1500ms'])


if __name__=='__main__':unittest.main()
