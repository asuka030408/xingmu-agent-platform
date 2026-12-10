"""JSON-lines bridge: only the existing project's allowlisted read tools, no model/API calls."""
import json
import sys
from pathlib import Path

sys.stdin.reconfigure(encoding='utf-8')
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from xingmu.agent import tools

ALLOWED={'get_overview','get_inventory','get_delivery_plan','get_maintenance','list_projects'}
for line in sys.stdin:
    try:
        request=json.loads(line)
        if set(request)!={'name','arguments'} or request['name'] not in ALLOWED:raise ValueError('工具未授权')
        if not isinstance(request['arguments'],dict):raise ValueError('工具参数格式错误')
        result=tools.execute(request['name'],request['arguments'])
        response={'data':result.data,'sources':result.sources,'intent':result.intent}
    except (ValueError,TypeError,KeyError):response={'error':'工具或参数不符合只读接口约定'}
    except Exception as exc:response={'error':'本地只读查询失败：'+type(exc).__name__}
    print(json.dumps(response,ensure_ascii=False,separators=(',',':')),flush=True)
