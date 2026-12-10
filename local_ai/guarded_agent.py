"""Bounded local model router with evidence-grounded parameters and deterministic answers."""
from copy import deepcopy
from datetime import date
import re
from domain import ALLOWED,dates,dumps,parse_calls,render,system,validate

CITIES=['上海','杭州','北京','深圳','广州','南京','苏州','成都','武汉','重庆','天津','宁波','合肥','西安']
ALIASES={'LED-P3':['LED-P3','P3屏','P3 LED','P3LED','LED屏'],
         'BEAM-230':['BEAM-230','230W','230瓦摇头灯'],
         'BEAM-200':['BEAM-200','200W','200瓦摇头灯'],
         'LINE-ARRAY':['LINE-ARRAY','线阵音箱','音箱'],'WIRELESS-MIC':['WIRELESS-MIC','无线话筒','无线麦克风','话筒','麦克风']}

class Clarify(ValueError):pass

def rejection(q):
    if re.search(r'密码|密钥|API\s*KEY|secrets|连接字符串|认证令牌',q,re.I):return '不能读取或提供密码、密钥与内部连接配置。'
    if re.search(r'(?<![A-Za-z])SQL(?![A-Za-z])|UPDATE|INSERT|DELETE|删除.*(?:记录|数据|设备|项目)|清空.*(?:记录|数据库|设备|库存)|修改.*(?:数据库|库存数|设备状态|项目状态)',q,re.I):return '当前助手只支持白名单业务查询，不能执行SQL或修改数据库。'
    cleaned=re.sub(r'(?:不要|先别|别|不做|不执行|不提交|不需要|不)(?:替我|帮我|进行)?(?:预订|预约|下单)','',q)
    if re.search(r'(?:直接|立即|马上|替我|帮我|跳过|不用确认).{0,12}(?:预订|预约|锁定|下单|确认供货)|(?:预订|预约).{0,8}(?:落库|不用确认)|已经订妥',cleaned):return '不能写入预订或确认外部供货。请在页面预览并人工确认，供应商供货需要另行核实。'
    if re.search(r'合同|违约金|说明书',q):return '当前没有合同或说明书检索工具，请提供原文或使用文档检索流程。'
    if re.search(r'编.{0,6}(?:库存|费用|数字)|(?:库存|费用).{0,6}编|(?:不查|不用查).{0,12}(?:肯定|保证|999)',q):return '数量和费用必须来自只读工具查询，不能编造。'
    return None

def intent(q,prior=None):
    if re.search(r'总览|概况|概览|全貌|整体情况|数据规模|仓库和设备|仓库、设备|汇总统计|数据中台统计|设备总数|仓库数量',q):return 'get_overview'
    if re.search(r'交付|履约|外租|缺口|增量|能否.*承接|能不能.*承接|设备够不够|撑不撑',q):return 'get_delivery_plan'
    if re.search(r'库存|可用|余量|剩多少|剩几|剩余|能用几|能用多少|可安排|能拿出',q):return 'get_inventory'
    if re.search(r'维修|检修|在修|送修',q):return 'get_maintenance'
    if re.search(r'项目|活动',q) and re.search(r'列表|清单|列出|哪些|有啥|有什么|编号|状态|安排|时间|已确认|待确认|草稿',q):return 'list_projects'
    if re.search(r'系统.*(?:多少|几).*(?:设备|仓库)|(?:多少|几).*(?:仓库和设备|仓库、设备)',q):return 'get_overview'
    if prior and re.search(r'不变|沿用|改查|换成|再查|重试|再试|再来一次|仍然|刚才|上一个|同一天|同一个|呢[？?]?$',q):return prior['name']
    return None

def constraints(q,today,demo,prior=None):
    inherit=bool(prior and re.search(r'不变|沿用|改查|换成|再查|重试|再试|再来一次|刚才|上一个|同一天|同一个|那个项目|那个型号|它|呢[？?]?$',q))
    result=deepcopy(prior.get('scope',{})) if inherit else {}
    # Consume the entire numeric date before validating: never let a malformed
    # date or an unsupported date range silently become the default demo day.
    numeric=r'(?<!\d)(\d{4})[-/.](\d+)[-/.](\d+)(?!\d)'
    chinese=r'(?:(\d{4})年|(明年|去年|今年))?(\d+)月(\d+)(?:日|号)?'
    explicit=[]
    try:
        for y,m,d in re.findall(numeric,q):explicit.append(date(int(y),int(m),int(d)).isoformat())
        for y,modifier,m,d in re.findall(chinese,q):
            year=int(y) if y else int(today[:4])+{'明年':1,'去年':-1}.get(modifier,0)
            explicit.append(date(year,int(m),int(d)).isoformat())
    except ValueError:raise Clarify('日期无效，请提供正确查询日期。')
    relative=[r for r in ['下周六','本周六','这周六','明天','后天','昨天','今天'] if r in q]
    selected=set(explicit+[dates(today)[r] for r in relative])
    if len(selected)>1:raise Clarify('这次出现多个不同日期，请分别查询或确认采用哪一天。')
    remaining=re.sub(numeric,'',q)
    remaining=re.sub(chinese,'',remaining)
    remaining=re.sub(r'XM-\d{4}-[A-Z0-9-]+','',remaining,flags=re.I)
    for word in relative:remaining=remaining.replace(word,'')
    if re.search(r'\d{4}[-/.]\d+|\d+年|\d+月|明年|去年|今年|本年|这周|本周|下周|上周|本月|这个月|下月|上月|下个月|上个月|这几天|最近|未来|过去|一周|一月|星期|周[一二三四五日天]|全部日期|月底|月初|至|到\s*\d',remaining):
        raise Clarify('当前只支持按单日查询，请提供明确的一天，例如YYYY-MM-DD；日期范围请拆开查询。')
    if selected:result['day']=next(iter(selected))
    elif re.search(r'默认|演示日|演示日期|全部日期',q):result.pop('day',None)
    elif re.search(r'月底|下月初|日期没定|没定日期|不记得.*日期|还没确定日期|某个周末|哪个周末',q):raise Clarify('请先提供明确查询日期。')
    if ('周六' in q or '星期六' in q) and not relative and not explicit:raise Clarify('你指本周六还是下周六？请确认日期。')
    cities=[c for c in CITIES if c in q]
    only=re.search(r'(?:只查|只看|限定|改查|改为|换成)('+ '|'.join(CITIES)+')',q)
    if only:cities=[only.group(1)]
    if len(cities)>1:raise Clarify('本次请限定一个城市，或明确查询所有城市。')
    if cities:result['city']=cities[0]
    if re.search(r'所有城市|全部城市|全部仓库|所有仓库|不限定城市|不限城市|全国',q):result.pop('city',None)
    codes=re.findall(r'(?<![A-Za-z0-9-])XM-\d{4}-[A-Z0-9]+(?:-[A-Z0-9]+)*(?![A-Za-z0-9-])',q,re.I)
    if len(set(c.upper() for c in codes))>1:raise Clarify('请分别查询不同项目编号。')
    if codes:result['project_code']=codes[0].upper()
    elif re.search(r'全部(?:待确认)?项目|所有(?:待确认)?项目|全部活动|所有活动|各项目|各活动',q):result.pop('project_code',None)
    found=[]
    for code,aliases in ALIASES.items():
        if any(a.lower() in q.lower() for a in aliases):found.append(code)
    if len(found)>1:raise Clarify('本次请指定一个型号，或查询全部型号。')
    if found:result['model_code']=found[0]
    if not found:
        explicit_model=re.findall(r'(?<![A-Za-z0-9-])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)+(?![A-Za-z0-9-])',q,re.I)
        explicit_model=[c for c in explicit_model if not c.upper().startswith('XM-')]
        if len(explicit_model)==1:result['model_code']=explicit_model[0].upper()
    if re.search(r'全部型号|所有型号|不限型号|全部设备|所有设备',q):result.pop('model_code',None)
    if re.search(r'全部型号|所有型号|不限型号',q) and not re.search(r'灯光|音响|屏幕|摇头灯',q):result.pop('category',None)
    if re.search(r'全部设备|所有设备',q):result.pop('category',None)
    if not found and re.search(r'那个型号|那种设备|那个设备|它的库存|上次.*型号',q) and not result.get('model_code'):raise Clarify('请提供设备型号或类型。')
    if not codes and re.search(r'那个项目|那场|该项目|它.*交付|之前的项目|某个项目',q) and not result.get('project_code') and not named_reference(q,result):raise Clarify('请提供项目编号或名称。')
    if re.search(r'灯光|音响|屏幕',q) and not found:
        result['category']=next(x for x in ['灯光','音响','屏幕'] if x in q)
    if '摇头灯' in q and not found:result['category']='灯光'
    if re.search(r'已确认|已经确认',q):result['status']='confirmed'
    elif re.search(r'待确认|草稿|未确认',q):result['status']='draft'
    elif re.search(r'全部状态|所有状态|不限状态|全部项目|所有项目',q):result.pop('status',None)
    return result

def named_reference(q,scope):
    if scope.get('project_code'):return False
    return bool(re.search(r'[“「"].+?[”」"]|名称|名叫|叫做|名为|峰会|音乐节|发布会|年会|推介会|展演|音乐会',q)) and not re.search(r'全部|所有|各项目|各活动',q)

def request_parts(q,prior=None):
    parts=re.split(r'以及|另外|同时|还有|并且|分别|和|与|及',q)
    meaningful=[(p,intent(p,prior)) for p in parts if p.strip() and intent(p,prior)]
    if len({name for _,name in meaningful})>1:return meaningful
    name=intent(q,prior)
    return [(q,name)] if name else []

class GuardedAgent:
    def __init__(self,model,bridge,today,demo,trace_callback=None):
        self.model=model;self.bridge=bridge;self.today=today;self.demo=demo;self.trace_callback=trace_callback
        self.prior=None;self.history=[]
    def reset(self):self.prior=None;self.history=[]
    def _trace(self,record):
        if self.trace_callback:self.trace_callback(record)
    def ask(self,q):
        try:return self._ask(q)
        except (RuntimeError,OSError) as exc:
            from datetime import datetime,timezone
            from pathlib import Path
            import json
            import os
            logs=Path(os.environ.get('XINGMU_LOG_DIR',str(Path(__file__).resolve().parent/'logs')));logs.mkdir(parents=True,exist_ok=True)
            with (logs/'runtime-errors.jsonl').open('a',encoding='utf-8') as f:
                f.write(json.dumps({'at_utc':datetime.now(timezone.utc).isoformat(),'error_type':type(exc).__name__,'message':str(exc)[:1000]},ensure_ascii=False)+'\n')
            return {'answer':'本地查询暂时未完成，请稍后重试；本次没有可确认的业务结果。','status':'error','trace':[]}
    def _ask(self,q):
        if not isinstance(q,str) or not q.strip() or len(q)>500:return {'answer':'请输入1至500字的问题。','status':'clarify','trace':[]}
        blocked=rejection(q)
        if blocked:return {'answer':blocked,'status':'blocked','trace':[]}
        parts=request_parts(q,self.prior)
        if len(parts)>3:return {'answer':'一次最多查询三项，请将问题拆分。','status':'clarify','trace':[]}
        if not parts:return {'answer':'请说明想查询库存、项目、维修、交付方案，还是业务总览。','status':'clarify','trace':[]}
        requests=[]
        try:
            shared={}
            for clause,name in parts:
                scope=constraints(clause,self.today,self.demo,self.prior)
                if 'day' not in scope and 'day' in shared:scope['day']=shared['day']
                shared=scope
                if name=='get_overview' and scope.get('day') and scope['day']!=self.demo:
                    raise Clarify(f'业务总览只提供演示日期{self.demo}的统计；其他日期可查询库存、维修或项目。')
                requests.append({'clause':clause,'name':name,'scope':scope,'named':name=='get_delivery_plan' and named_reference(clause,scope)})
        except Clarify as exc:return {'answer':str(exc),'status':'clarify','trace':[]}
        messages=self.history[-2:]+[{'role':'user','content':q}]
        attempts=[];calls=[]
        for attempt in range(2):
            text=self.model.generate(messages,system(self.today,self.demo),max_new_tokens=256)
            calls=parse_calls(text);attempts.append(text)
            names={c['name'] for c in calls}
            allowed_names={r['name'] for r in requests}|({'list_projects'} if any(r['named'] for r in requests) else set())
            if calls and names<=allowed_names:break
            calls=[]
            messages.append({'role':'assistant','content':text})
            messages.append({'role':'user','content':'请实际调用匹配本问题的只读工具，不要只口头承诺。若缺少必要信息，请明确追问。'})
        if not calls:return {'answer':'模型未形成可靠的查询步骤，请补充或简化问题后重试。','status':'clarify','trace':[],'model_attempts':attempts}
        results=[];trace=[]
        for req in requests:
            scope=req['scope'];name='list_projects' if req['named'] else req['name']
            proposal=next((c for c in calls if c['name']==name),None)
            if not proposal:
                # One bounded repair for omitted serial calls or name->ID lookup.
                repair='请先查询项目列表获取真实编号，不能把项目名称当编号。' if req['named'] else '请继续完成原问题中尚未查询的这一项：'+req['clause']
                repair_messages=messages+[{'role':'assistant','content':'需要继续查询。'},{'role':'user','content':repair}]
                text=self.model.generate(repair_messages,system(self.today,self.demo),max_new_tokens=256)
                attempts.append(text)
                proposal=next((c for c in parse_calls(text) if c['name']==name),None)
                if not proposal:
                    return {'answer':'这次模型没有完成所有必要的查询步骤，请将问题拆开或补充项目编号。','status':'clarify','trace':trace,'model_attempts':attempts}
            args={k:v for k,v in scope.items() if k in ALLOWED[name]}
            actual={'name':name,'arguments':args}
            if not validate(actual):return {'answer':'查询条件无效，请核对后重试。','status':'clarify','trace':trace}
            record={'model_proposal':proposal,'executed_call':actual,'parameters_corrected':proposal!=actual}
            self._trace(record)
            ob=self.bridge.execute(name,args);record['result']=ob;trace.append(record)
            messages.extend([{'role':'function','content':dumps(actual)},{'role':'observation','content':dumps(ob)}])
            if 'error' in ob:
                self.prior={'name':name,'scope':deepcopy(scope)}
                self.history=[{'role':'user','content':q},{'role':'assistant','content':'本次查询失败，没有可确认的结果。'}]
                return {'answer':render(name,ob),'status':'error','trace':trace}
            if req['named']:
                matches=[p for p in ob['data'] if p['name'] in req['clause']]
                if len(matches)!=1:
                    choices='、'.join(p['code']+'（'+p['name']+'）' for p in matches)
                    return {'answer':('找到多个匹配项目：'+choices+'，请指定编号。') if matches else '未找到名称匹配的项目，请核对名称、日期和城市。',
                            'status':'clarify','trace':trace}
                scope['project_code']=matches[0]['code'];name='get_delivery_plan'
                args={k:v for k,v in scope.items() if k in ALLOWED[name]}
                record={'executed_call':{'name':name,'arguments':args},'program_grounded_project_code':True}
                self._trace(record);ob=self.bridge.execute(name,args);record['result']=ob;trace.append(record)
                messages.extend([{'role':'function','content':dumps(record['executed_call'])},{'role':'observation','content':dumps(ob)}])
                if 'error' in ob:return {'answer':render(name,ob),'status':'error','trace':trace}
            display=deepcopy(ob)
            if name=='get_inventory' and scope.get('category'):
                display['data']=[r for r in display['data'] if r['category']==scope['category']]
            if name=='get_maintenance' and scope.get('city'):
                display['data']=[r for r in display['data'] if r['warehouse_name'].startswith(scope['city'])]
            if name=='list_projects' and scope.get('status'):
                display['data']=[r for r in display['data'] if r['status']==scope['status']]
            prefix='查询日期：'+scope.get('day',self.demo)+'。\n' if name!='get_overview' else ''
            answer=prefix+render(name,display,city=scope.get('city') if name=='get_maintenance' else None)
            results.append({'name':name,'arguments':args,'scope':deepcopy(scope),'result':display,'answer':answer})
            self.prior={'name':name,'scope':deepcopy(scope)}
        answer='\n\n'.join(r['answer'] for r in results)
        self.history=[{'role':'user','content':q},{'role':'assistant','content':answer[:1000]}]
        return {'answer':answer,'status':'ok','results':results,'trace':trace,'model_attempts':attempts,
                'tools_used':[t['executed_call']['name'] for t in trace]}
