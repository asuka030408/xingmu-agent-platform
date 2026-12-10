"""Cost-saving boundaries and authoritative field preservation. No network or DB writes."""
from copy import deepcopy
from datetime import date
import json
import os
import unittest
from unittest.mock import MagicMock, patch

from xingmu.agent import answers, deepseek, runtime, tools

DEMO = date(2026, 11, 28)
TODAY = date(2026, 12, 10)


def call(name, arguments=None):
    return {'id': 'call_test', 'type': 'function', 'function': {
        'name': name, 'arguments': json.dumps(arguments or {}, ensure_ascii=False)}}


def inventory():
    return tools.ToolResult('inventory', ['assets', 'warehouses'], [
        {'warehouse': '上海浦东仓', 'code': 'LED-P3', 'name': 'P3屏', 'available': 2, 'total': 5},
        {'warehouse': '杭州余杭仓', 'code': 'BEAM-230', 'name': '摇头灯', 'available': 0, 'total': 7}])


def plan(code='XM-2026-003', units=0, cost='0'):
    return tools.ToolResult('project_plan', ['projects'], {
        'day': DEMO.isoformat(), 'projects': [{'code': code, 'name': '演示项目', 'city': '上海',
            'external_units': units, 'estimated_extra_cost': cost}],
        'external_units': units, 'estimated_extra_cost': cost})


class FixedAnswerTests(unittest.TestCase):
    def run_question(self, question, proposal, result, *, history=None, enabled=True, extra_calls=None):
        first = {'content': None, 'tool_calls': [proposal] + (extra_calls or [])}
        responses = [(first, 'tool_calls'), ({'content': '原模型回答'}, 'stop')]
        with patch.dict(os.environ, {'XM_TEMPLATE_ANSWERS': '1' if enabled else '0'}), \
             patch('xingmu.agent.runtime.services.demo_day', return_value=DEMO), \
             patch('xingmu.agent.runtime.deepseek.complete', side_effect=responses) as model, \
             patch('xingmu.agent.runtime.tools.execute', return_value=deepcopy(result)):
            output = runtime.ask(question, history)
        return output, model.call_count

    def test_preserves_all_inventory_rows_and_zero_values_with_one_call(self):
        output, calls = self.run_question('默认演示日库存明细', call('get_inventory'), inventory())
        self.assertEqual(calls, 1);self.assertEqual(output['model_calls'], 1)
        self.assertEqual(output['answer_mode'], 'verified_template')
        self.assertEqual(output['data'], inventory().data)
        self.assertIn('可用2台，总数5台', output['answer']);self.assertIn('可用0台，总数7台', output['answer'])
        self.assertIn('合计：可用2台，总数12台', output['answer'])

    def test_turning_off_restores_original_second_call(self):
        old, count = self.run_question('默认演示日库存明细', call('get_inventory'), inventory(), enabled=False)
        new, _ = self.run_question('默认演示日库存明细', call('get_inventory'), inventory())
        self.assertEqual(count, 2);self.assertEqual(old['answer_mode'], 'model')
        for field in ['data', 'sources', 'intent', 'tools_used', 'model']:
            self.assertEqual(old[field], new[field])

    def test_nonempty_zero_plan_is_not_missing(self):
        result, calls = self.run_question('XM-2026-003外租缺口和增量费用', call('get_delivery_plan', {'project_code': 'XM-2026-003'}), plan())
        self.assertEqual(calls, 1);self.assertIn('XM-2026-003', result['answer'])
        self.assertIn('外租缺口0台', result['answer']);self.assertNotIn('没有找到', result['answer'])

    def test_empty_plan_does_not_claim_delivery_possible(self):
        value = plan();value.data['projects'] = []
        result, calls = self.run_question('外租缺口和增量费用', call('get_delivery_plan'), value)
        self.assertEqual(calls, 1);self.assertIn('没有找到', result['answer']);self.assertNotIn('可用自有设备交付', result['answer'])

    def test_external_cost_keeps_precision_and_pending_supplier(self):
        result, count = self.run_question('外租缺口和增量费用', call('get_delivery_plan'), plan(units=2, cost='610.25'))
        self.assertEqual(count, 1);self.assertIn('增量费用610.25元', result['answer'])
        self.assertIn('供应商确认', result['answer']);self.assertNotIn('外租费用610.25', result['answer'])

    def test_wrong_tool_or_omitted_scope_never_gets_template(self):
        for q, proposal in [('上海库存', call('get_inventory')),
            ('明天库存', call('get_inventory')), ('LED-P3库存', call('get_inventory')),
            ('库存', call('list_projects'))]:
            with self.subTest(q=q):
                output, count = self.run_question(q, proposal, inventory())
                self.assertEqual(count, 2);self.assertEqual(output['answer_mode'], 'model')

    def test_fabricated_extra_filter_does_not_match(self):
        result, count = self.run_question('库存', call('get_inventory', {'city': '上海'}), inventory())
        self.assertEqual(count, 2);self.assertEqual(result['answer'], '原模型回答')

    def test_multiple_calls_preserve_loop(self):
        result, count = self.run_question('库存', call('get_inventory'), inventory(), extra_calls=[call('get_inventory')])
        self.assertEqual(count, 2);self.assertEqual(result['answer_mode'], 'model')

    def test_contextual_requests_preserve_loop(self):
        history = [{'role': 'user', 'content': '明天上海LED-P3库存'}]
        result, count = self.run_question('库存', call('get_inventory'), inventory(), history=history)
        self.assertEqual(count, 2);self.assertEqual(result['answer_mode'], 'model')

    def test_all_detailed_or_ambiguous_questions_stay_with_model(self):
        excluded = ['上海库存和维修设备', '这周库存', '2026-12-123库存', '2026-02-30库存',
            '明天和后天库存', '比较上海和杭州库存', '上海LED-P3库存为什么少了', '库存按型号汇总排序',
            '上海库存，顺便看看天气', '查询库存并帮我预订', '设备够不够用', '交付汇总并推荐最优方案',
            'XM-2026-003交付汇总请列出每台设备', '上海维修设备', '浦东科技峰会交付汇总',
            '上海XM-2026-003交付汇总', '待确认项目列表', '库存只看灯光', '明天业务总览', '交付汇总', 'XM-2026-003交付汇总']
        for question in excluded:
            with self.subTest(question=question):
                self.assertIsNone(answers.match_query(question, [], TODAY, DEMO))

    def test_relative_date_and_exact_model_scope(self):
        query = answers.match_query('请查询下周六上海LED-P3库存', [], TODAY, DEMO)
        self.assertEqual(query.arguments, {'day': '2026-12-19', 'city': '上海', 'model_code': 'LED-P3'})

    def test_equivalent_default_day_and_model_case(self):
        value = inventory();value.data[1:] = []
        query = answers.match_query('演示日上海LED-P3库存', [], TODAY, DEMO)
        self.assertIsNotNone(answers.verified_answer(query, call('get_inventory', {'day': '2026-11-28', 'city': '上海', 'model_code': 'led-p3'}), value, DEMO))

    def test_corrupt_data_or_mismatched_filter_is_not_templated(self):
        for field, value in [('available', 6), ('available', True), ('available', '2'), ('total', -1), ('warehouse', None)]:
            result = inventory();result.data[0][field] = value
            output, count = self.run_question('库存', call('get_inventory'), result)
            self.assertEqual(count, 2);self.assertEqual(output['answer_mode'], 'model')
        value = inventory()
        self.assertIsNone(answers.verified_answer(answers.match_query('上海库存', [], TODAY, DEMO), call('get_inventory', {'city': '上海'}), value, DEMO))

    def test_inconsistent_plan_totals_and_date_keep_loop(self):
        for field, value in [('external_units', 8), ('estimated_extra_cost', 123), ('day', '2026-11-29')]:
            result = plan();result.data[field] = value
            _, count = self.run_question('外租缺口和增量费用', call('get_delivery_plan'), result)
            self.assertEqual(count, 2)

    def test_complete_project_fields_and_status(self):
        result = tools.ToolResult('project_list', ['projects'], [{
            'code': 'XM-2026-000', 'name': '已确认项目', 'city': '上海', 'status': 'confirmed', 'venue': '演示会场', 'priority': 2,
            'starts_at': '2026-11-28 09:00:00', 'ends_at': '2026-11-28 18:00:00',
            'required_units': 11, 'prep_hours': 6, 'return_hours': 4}])
        out, count = self.run_question('项目列表', call('list_projects'), result)
        self.assertEqual(count, 1)
        for fact in ['XM-2026-000', '已确认项目', '上海', '演示会场', '优先级2', '已确认', '2026-11-28 09:00:00', '2026-11-28 18:00:00', '需求11台', '备货缓冲6小时', '归还缓冲4小时']:
            self.assertIn(fact, out['answer'])

    def test_repair_id_reason_times_and_date(self):
        value = tools.ToolResult('maintenance', ['maintenance'], [{'asset_code': 'SH-LED-05', 'model_code': 'LED-P3',
            'warehouse_name': '上海浦东仓', 'reason': '电源故障', 'starts_at': '2026-11-27 10:00:00', 'ends_at': '2026-11-29 10:00:00'}])
        result, count = self.run_question('维修设备列表', call('get_maintenance'), value)
        self.assertEqual(count, 1)
        for fact in ['SH-LED-05', 'LED-P3', '电源故障', '2026-11-27 10:00:00', '2026-11-29 10:00:00']:
            self.assertIn(fact, result['answer'])
        value.data[0]['ends_at'] = '2026-11-27 11:00:00'
        _, count = self.run_question('维修设备列表', call('get_maintenance'), value)
        self.assertEqual(count, 2)

    def test_overview_and_empty_inventory(self):
        overview = tools.ToolResult('overview', ['assets'], {'day': '2026-11-28', 'warehouses': 2, 'assets': 48, 'draft_projects': 3, 'maintenance_assets': 2})
        result, count = self.run_question('业务总览', call('get_overview'), overview)
        self.assertEqual(count, 1);self.assertIn('设备48台', result['answer'])
        value = inventory();value.data.clear()
        result, count = self.run_question('库存', call('get_inventory'), value)
        self.assertEqual(count, 1);self.assertIn('不能据此认定库存为零', result['answer'])

    def test_unknown_usage_is_not_reported_as_free(self):
        result, _ = self.run_question('库存', call('get_inventory'), inventory())
        self.assertIsNone(result['usage'])


class UsageTests(unittest.TestCase):
    def test_preserve_api_usage_without_changing_complete_signature(self):
        payload = {'choices': [{'message': {'content': 'ok'}, 'finish_reason': 'stop'}],
                   'usage': {'prompt_tokens': 123, 'completion_tokens': 7, 'total_tokens': 130,
                             'prompt_cache_hit_tokens': 100, 'prompt_cache_miss_tokens': 23}}
        response = MagicMock();response.__enter__.return_value.read.return_value = json.dumps(payload).encode()
        with patch.object(deepseek, 'deepseek_api_key', return_value='test-placeholder'), patch.object(deepseek, 'urlopen', return_value=response):
            self.assertEqual(deepseek.complete([], [], 'auto'), ({'content': 'ok'}, 'stop'))
        self.assertEqual(deepseek.last_usage()['total_tokens'], 130)
        deepseek.clear_usage();self.assertIsNone(deepseek.last_usage())


if __name__ == '__main__':
    unittest.main(verbosity=2)
