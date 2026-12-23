"""Conservative source rendering is not a claim of full semantic verification."""
import copy
import json
import unittest
from pathlib import Path

from rag_tech_retriever.platform.community_summary import (
    parse_summary,
    preserve_source_order,
    retain_public_evidence,
)

ROOT=Path(__file__).resolve().parents[1]


class OrderingSource(unittest.TestCase):
    def test_both_actual_failed_answers_preserve_source_not_the_bad_advice(self):
        for name in ('fragment-contextual.log','fragment-ordered.log'):
            with self.subTest(name=name):
                result=json.loads((ROOT/'output/community-vue'/name).read_text(encoding='utf-8'))['result']
                before=copy.deepcopy(result)
                actual=next(p['text'] for p in result['summary'] if '合并后' in p['text'])
                rendered=parse_summary({'summary':result['summary']},result['evidence'])
                self.assertEqual(rendered['mode'],'ai_summary')
                self.assertEqual(len(rendered['summary']),3)
                self.assertEqual(rendered['summary'][1]['presentation'],'source_order')
                self.assertNotIn(actual,json.dumps(rendered,ensure_ascii=False))
                self.assertEqual(rendered['evidence'],result['evidence'])
                self.assertNotIn('presentation',rendered['summary'][0])
                self.assertEqual(before,result)

    def test_verbatim_order_does_not_get_changed_and_paraphrases_are_not_declared_wrong(self):
        source='在打印之前查看和更新结果。完成核对后再发送。'
        self.assertFalse(preserve_source_order('完成核对后再发送。',[source]))
        self.assertFalse(preserve_source_order('完成 核对后再发送。',[source]))
        self.assertTrue(preserve_source_order('核对完再发送。',[source]))
        result=parse_summary({'summary':[{'text':'核对完再发送。','citations':[0]}]},
                             [{'post_id':'a','version':1,'title':'流程','quote':source}])
        self.assertEqual(result['summary'][0]['presentation'],'source_order')
        self.assertNotIn('错误',result['summary'][0]['text'])
        self.assertNotIn('不支持',result['summary'][0]['text'])
        self.assertEqual(result['evidence'][0]['quote'],source)

    def test_separate_quotes_cannot_manufacture_a_supported_order(self):
        self.assertTrue(preserve_source_order('先核对再发送。',['先核对','再发送。']))
        self.assertTrue(preserve_source_order('After saving, send the file.',['Send the file before saving.']))
        for text in ('当前可以查看文件。','前端和后端分离。','这份名单包含姓名。'):
            with self.subTest(text=text):self.assertFalse(preserve_source_order(text,['其他资料。']))

    def test_server_marker_survives_recheck_but_disappears_with_its_source(self):
        excerpts=[{'post_id':'a','version':1,'title':'流程','quote':'插入域后，在完成合并之前先预览。'},
                  {'post_id':'b','version':1,'title':'适用范围','quote':'通知同版式。'}]
        result=parse_summary({'summary':[{'text':'合并后先预览。','citations':[0]},
                                         {'text':'同版式通知。','citations':[1]}]},excerpts)
        self.assertEqual(retain_public_evidence(result,{('a',1),('b',1)}),result)
        changed=retain_public_evidence(result,{('b',1)})
        self.assertEqual(changed['summary'],[{'text':'同版式通知。','citations':[0]}])
        self.assertNotIn('source_order',json.dumps(changed))
        with self.assertRaises(ValueError):
            parse_summary({'summary':[{'text':'伪造服务端标记','citations':[0],'presentation':'source_order'}]},excerpts)
