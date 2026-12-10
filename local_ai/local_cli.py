"""Interactive local BF16 LoRA read-only business assistant. No DeepSeek calls."""
import argparse
from datetime import datetime,timezone,timedelta
import json
import os
from pathlib import Path

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    root=Path(__file__).resolve().parent
    parser.add_argument('--adapter',default=str(root.parent/'models/xingmu-qwen2.5-1.5b-lora-v2'))
    parser.add_argument('--base-model',default='Qwen/Qwen2.5-1.5B-Instruct')
    parser.add_argument('--offline',action='store_true',help='Use only already-downloaded base model files')
    parser.add_argument('--tool-python',help='Python executable for the project database tools')
    parser.add_argument('--question')
    parser.add_argument('--startup-question',help='Run one visible read-only query, then remain interactive')
    parser.add_argument('--quiet-trace',action='store_true')
    args=parser.parse_args()
    if args.offline:os.environ['HF_HUB_OFFLINE']='1'
    if args.tool_python:os.environ['XINGMU_TOOL_PYTHON']=args.tool_python
    os.environ['TOKENIZERS_PARALLELISM']='false';os.environ['PYTORCH_CUDA_ALLOC_CONF']='expandable_segments:False'
    from bridge_client import BridgeClient
    from guarded_agent import GuardedAgent
    from local_model import LocalModel
    log_root=Path(os.environ.get('XINGMU_LOG_DIR',str(root/'logs')));log_root.mkdir(parents=True,exist_ok=True)
    logs=log_root/'sessions';logs.mkdir(exist_ok=True)
    path=logs/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')+'.jsonl')
    with BridgeClient() as bridge,path.open('w',encoding='utf-8',buffering=1) as logfile:
        overview=bridge.execute('get_overview',{})
        if 'error' in overview:raise RuntimeError('本地项目数据库未就绪：'+overview['error'])
        today=datetime.now(timezone(timedelta(hours=8))).date().isoformat();demo=overview['data']['day']
        print(f'今天：{today}；默认演示日期：{demo}。未指定日期时按演示日查询。',flush=True)
        print('正在加载本地BF16模型与LoRA适配器……',flush=True)
        model=LocalModel(args.adapter,args.base_model,offline=args.offline)
        def trace(record):
            if not args.quiet_trace:
                if record.get('model_proposal'):print('[模型提议]',json.dumps(record['model_proposal'],ensure_ascii=False),flush=True)
                print('[实际工具]',json.dumps(record['executed_call'],ensure_ascii=False),flush=True)
                if record.get('parameters_corrected'):print('[条件校验] 已按用户明确条件规范化参数。',flush=True)
                if record.get('program_grounded_project_code'):print('[编号定位] 编号来自项目查询结果，不由模型猜测。',flush=True)
        agent=GuardedAgent(model,bridge,today,demo,trace)
        ready={'at_utc':datetime.now(timezone.utc).isoformat(),'adapter':args.adapter,'today':today,'demo':demo,'pid':os.getpid(),'model':model.actual}
        (log_root/'cli-ready.json').write_text(json.dumps(ready,ensure_ascii=False,indent=2),encoding='utf-8')
        print('已就绪：库存、项目、维修、交付、总览。输入 /clear 清除上下文，/exit 退出。',flush=True)
        pending=args.question or args.startup_question
        while True:
            try:q=pending if pending else input('\n你> ').strip()
            except (EOFError,KeyboardInterrupt):break
            is_startup=bool(pending);pending=None
            if q in ['/exit','exit','退出']:break
            if q=='/clear':agent.reset();print('上下文已清除。');continue
            if not q:continue
            try:result=agent.ask(q)
            except KeyboardInterrupt:
                print('\n本次查询已中断。');continue
            print('\n助手> '+result['answer'],flush=True)
            logfile.write(json.dumps({'at_utc':datetime.now(timezone.utc).isoformat(),'question':q,**result},ensure_ascii=False)+'\n')
            if is_startup:
                ready.update(startup_question=q,startup_status=result['status'],startup_answer=result['answer'])
                (log_root/'cli-ready.json').write_text(json.dumps(ready,ensure_ascii=False,indent=2),encoding='utf-8')
            if args.question:break
        print('本次问题、模型提议和实际调用已保存：'+str(path),flush=True)

if __name__=='__main__':main()
