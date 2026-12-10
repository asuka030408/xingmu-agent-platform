"""Deterministic answers for a deliberately small set of complete, single queries.

The model still chooses the tool. A full question match, identical tool arguments,
and valid result fields are required before skipping its final API call.
"""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import re


@dataclass(frozen=True)
class FixedQuery:
    name: str
    arguments: dict
    day: str


def match_query(question: str, history: list, today: date, demo_day: date | None) -> FixedQuery | None:
    # A short follow-up may inherit unstated filters. Leave every contextual
    # conversation to the original model loop until independently supported.
    if history or demo_day is None:
        return None
    q = re.sub(r'\s+', '', question).rstrip('。！？?!')
    q = re.sub(r'^(?:请|麻烦)?(?:帮我)?(?:查询|查一下|查看|查|看看|列出)?', '', q, count=1)
    day = demo_day
    specified = False
    m = re.match(r'^(\d{4}-\d{2}-\d{2}|默认演示日|演示日期|演示日|今天|明天|后天|昨天|本周六|下周六)(?:的)?', q)
    if m:
        word = m.group(1);q = q[m.end():];specified = True
        if word in ('默认演示日', '演示日期', '演示日'):
            day = demo_day
        elif word in ('今天', '明天', '后天', '昨天'):
            day = today + timedelta(days={'今天': 0, '明天': 1, '后天': 2, '昨天': -1}[word])
        elif word in ('本周六', '下周六'):
            day = today + timedelta(days=(5 if word == '本周六' else 12) - today.weekday())
        else:
            try:
                day = date.fromisoformat(word)
            except ValueError:
                return None
    if q in ('业务总览', '业务概况', '数据总览', '业务总览是什么'):
        return FixedQuery('get_overview', {}, demo_day.isoformat()) if day == demo_day else None
    args = {'day': day.isoformat()} if specified else {}
    city = re.match(r'^(上海|杭州|所有城市|全部城市)(?:的)?', q)
    if city:
        if city.group(1) in ('上海', '杭州'):
            args['city'] = city.group(1)
        q = q[city.end():]
    inventory = re.fullmatch(r'(?:(?P<model>[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+)(?:的)?)?(?:可用库存|库存)(?:明细|列表|清单|有多少|是多少|还有多少|多少|有多少台)?', q, re.I)
    if inventory and not (inventory.group('model') or '').upper().startswith('XM-'):
        if inventory.group('model'):
            args['model_code'] = inventory.group('model').upper()
        return FixedQuery('get_inventory', args, day.isoformat())
    if q in ('维修设备', '在修设备', '维修设备列表', '在修设备列表', '维修清单', '维修设备清单', '哪些设备正在维修', '有哪些设备正在维修') and not city:
        return FixedQuery('get_maintenance', args, day.isoformat())
    if q in ('项目列表', '项目清单', '有哪些项目', '项目有哪些'):
        return FixedQuery('list_projects', args, day.isoformat())
    plan = re.fullmatch(r'(?:项目)?(?P<project>XM-\d{4}-[A-Z0-9]+(?:-[A-Z0-9]+)*)?(?:的)?(?:交付缺口和增量费用|外租缺口和增量费用|交付缺口与增量费用|外租缺口与增量费用)', q, re.I)
    if plan and not (city and plan.group('project')):
        if plan.group('project'):
            args['project_code'] = plan.group('project').upper()
        return FixedQuery('get_delivery_plan', args, day.isoformat())
    return None


def _canonical(arguments: dict, name: str, demo_day: str) -> dict:
    result = {k: v.strip() if isinstance(v, str) else v for k, v in arguments.items() if v is not None}
    if result.get('day') == demo_day:
        result.pop('day')
    if name == 'get_inventory' and isinstance(result.get('model_code'), str):
        result['model_code'] = result['model_code'].upper()
    return result


def _count(value) -> int:
    if type(value) is not int or value < 0:
        raise ValueError('Invalid count')
    return value


def _text(value) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Invalid text field')
    return value


def _money(value) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (str, int, float, Decimal)):
        raise ValueError('Invalid money')
    result = Decimal(str(value))
    if not result.is_finite() or result < 0:
        raise ValueError('Invalid money')
    return result


def _amount(value) -> str:
    return format(_money(value).normalize(), 'f')


def _time(value) -> str:
    text = _text(value)
    datetime.fromisoformat(text)
    return text


def _render(query: FixedQuery, data) -> str:
    name, args = query.name, query.arguments
    heading = f'查询日期：{query.day}。'
    if name == 'get_overview':
        if data['day'] != query.day:
            raise ValueError('Overview date mismatch')
        return (f"演示日期：{data['day']}；仓库{_count(data['warehouses'])}个，设备{_count(data['assets'])}台，"
                f"待确认项目{_count(data['draft_projects'])}个，在修设备{_count(data['maintenance_assets'])}台。")
    if name == 'get_delivery_plan':
        if data['day'] != query.day or not isinstance(data['projects'], list):
            raise ValueError('Plan date or list mismatch')
        projects = data['projects']
        if _count(data['external_units']) != sum(_count(p['external_units']) for p in projects):
            raise ValueError('External total mismatch')
        if _money(data['estimated_extra_cost']) != sum((_money(p['estimated_extra_cost']) for p in projects), Decimal(0)):
            raise ValueError('Cost total mismatch')
        if not projects:
            return heading + '\n没有找到符合条件的待确认项目；不能把空结果解释为该项目零缺口或能够交付。'
        lines = [heading, f"外租缺口{data['external_units']}台，估算增量费用{_amount(data['estimated_extra_cost'])}元。"]
        for p in projects:
            code = _text(p['code']);city = _text(p['city'])
            if args.get('project_code', code) != code or args.get('city', city) != city:
                raise ValueError('Plan filter mismatch')
            lines.append(f"{code}（{_text(p['name'])}）：外租{_count(p['external_units'])}台，估算增量费用{_amount(p['estimated_extra_cost'])}元。")
        if data['external_units']:
            lines.append('外租尚待供应商确认。')
        lines.append('仅查询，未执行预订；增量费用包括调拨、替代溢价及外租，不含人工、车辆固定成本和税费。')
        return '\n'.join(lines)
    if not isinstance(data, list):
        raise ValueError('Expected rows')
    if not data:
        return heading + '\n' + {'get_inventory': '没有找到符合条件的库存记录，不能据此认定库存为零。',
            'get_maintenance': '没有找到符合条件的在修设备记录；可用情况仍应查询库存。',
            'list_projects': '没有找到符合条件的项目记录。'}[name]
    lines = [heading]
    for row in data:
        if name == 'get_inventory':
            warehouse, code = _text(row['warehouse']), _text(row['code'])
            available, total = _count(row['available']), _count(row['total'])
            if available > total or args.get('model_code', code.upper()) != code.upper() or not warehouse.startswith(args.get('city', '')):
                raise ValueError('Inventory value or filter mismatch')
            lines.append(f'{warehouse} {code}（{_text(row["name"])}）：可用{available}台，总数{total}台。')
        elif name == 'get_maintenance':
            start, end = _time(row['starts_at']), _time(row['ends_at'])
            if datetime.fromisoformat(start) >= datetime.fromisoformat(end):
                raise ValueError('Invalid repair interval')
            day_start = datetime.fromisoformat(query.day)
            if not (datetime.fromisoformat(start) < day_start + timedelta(days=1) and datetime.fromisoformat(end) > day_start):
                raise ValueError('Repair date mismatch')
            lines.append(f"{_text(row['asset_code'])}（{_text(row['warehouse_name'])}，{_text(row['model_code'])}）：{_text(row['reason'])}；{start}至{end}。")
        elif name == 'list_projects':
            city, status = _text(row['city']), _text(row['status'])
            if args.get('city', city) != city or status not in ('confirmed', 'draft'):
                raise ValueError('Project filter or status mismatch')
            start, end = _time(row['starts_at']), _time(row['ends_at'])
            if datetime.fromisoformat(start).date().isoformat() != query.day:
                raise ValueError('Project date mismatch')
            if datetime.fromisoformat(start) >= datetime.fromisoformat(end):
                raise ValueError('Project time mismatch')
            label = {'confirmed': '已确认', 'draft': '待确认'}[status]
            lines.append(f"{_text(row['code'])}（{_text(row['name'])}），{city}，{_text(row['venue'])}，{label}，{start}至{end}，需求{_count(row['required_units'])}台；备货缓冲{_count(row['prep_hours'])}小时、归还缓冲{_count(row['return_hours'])}小时，优先级{_count(row['priority'])}。")
        else:
            raise ValueError('Unsupported tool')
    if name == 'get_inventory':
        lines.append(f"合计：可用{sum(row['available'] for row in data)}台，总数{sum(row['total'] for row in data)}台；尚未分配给待确认项目。")
    return '\n'.join(lines)


def verified_answer(query: FixedQuery | None, call: dict, result, demo_day: date) -> str | None:
    if query is None or result is None:
        return None
    try:
        function = call['function']
        import json
        arguments = json.loads(function['arguments'])
        if function['name'] != query.name or not isinstance(arguments, dict):
            return None
        if _canonical(arguments, query.name, demo_day.isoformat()) != _canonical(query.arguments, query.name, demo_day.isoformat()):
            return None
        return _render(query, result.data)
    except (KeyError, TypeError, ValueError, InvalidOperation, OverflowError):
        # A schema change or inconsistent data must not produce a fabricated
        # successful answer. The original model loop still has the tool result.
        return None
