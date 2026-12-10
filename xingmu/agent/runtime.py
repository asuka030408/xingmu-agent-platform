"""Model-directed tools with verified fixed answers and bounded complex loops."""

import json
import os
from datetime import datetime
from threading import BoundedSemaphore
from zoneinfo import ZoneInfo

from . import answers, deepseek, prompts, tools
from .. import services
from .errors import AgentError

_model_slots = BoundedSemaphore(4)
MAX_ROUNDS = 4
MAX_TOOLS = 6


def _history(items: object) -> list[dict]:
    if items is None:
        return []
    if not isinstance(items, list) or len(items) > 6:
        raise AgentError("对话历史最多保留 6 条。", 400)
    cleaned = []
    for item in items:
        if not isinstance(item, dict) or set(item) != {"role", "content"}:
            raise AgentError("对话历史格式无效。", 400)
        if item["role"] not in ("user", "assistant") or not isinstance(item["content"], str) or len(item["content"]) > 500:
            raise AgentError("对话历史格式无效。", 400)
        cleaned.append(item)
    return cleaned


def _call_tool(call: dict) -> tuple[dict, tools.ToolResult | None]:
    try:
        call_id = call["id"]
        function = call["function"]
        name = function["name"]
        arguments = json.loads(function["arguments"])
        if not isinstance(call_id, str) or not call_id or not isinstance(name, str):
            raise ValueError("工具调用格式无效")
        result = tools.execute(name, arguments)
        content = {"data": result.data, "sources": result.sources}
        return {"role": "tool", "tool_call_id": call_id,
                "content": json.dumps(content, ensure_ascii=False)}, result
    except (KeyError, TypeError, json.JSONDecodeError, ValueError) as exc:
        call_id = call.get("id") if isinstance(call, dict) else None
        if not isinstance(call_id, str) or not call_id:
            raise AgentError("模型返回的工具调用格式无效。") from exc
        return {"role": "tool", "tool_call_id": call_id,
                "content": json.dumps({"error": str(exc)}, ensure_ascii=False)}, None


def ask(question: str, history: object = None) -> dict:
    if not isinstance(question, str) or not question.strip() or len(question) > 500:
        raise AgentError("请输入 500 字以内的问题。", 400)
    cleaned_history = _history(history)
    today = datetime.now(ZoneInfo('Asia/Shanghai')).date()
    demo_day = services.demo_day()
    fixed_query = answers.match_query(question.strip(), cleaned_history, today, demo_day) if os.getenv('XM_TEMPLATE_ANSWERS', '1') == '1' else None
    messages = [{"role": "system", "content": prompts.system_prompt(today=today, demo_day=demo_day)}, *cleaned_history,
                {"role": "user", "content": question.strip()}]
    if not _model_slots.acquire(blocking=False):
        raise AgentError("Agent 正在处理较多请求，请稍后重试。", 503)
    try:
        used = []
        sources = []
        selected = None
        model_calls = 0
        usages = []

        def response(answer, mode):
            aggregate = None
            if usages:
                aggregate = {'reported_model_calls': len(usages), 'complete': len(usages) == model_calls}
                for key in ('prompt_tokens', 'completion_tokens', 'total_tokens', 'prompt_cache_hit_tokens', 'prompt_cache_miss_tokens'):
                    if all(key in usage for usage in usages):
                        aggregate[key] = sum(usage[key] for usage in usages)
            return {'intent': selected.intent, 'answer': answer, 'sources': sources,
                    'data': selected.data, 'tools_used': used, 'model': deepseek.MODEL,
                    'answer_mode': mode, 'model_calls': model_calls, 'usage': aggregate}

        for round_number in range(MAX_ROUNDS):
            deepseek.clear_usage()
            model_calls += 1
            message, finish_reason = deepseek.complete(
                messages, tools.TOOL_SPECS, "required" if round_number == 0 else "auto"
            )
            if deepseek.last_usage():
                usages.append(deepseek.last_usage())
            if finish_reason in ("length", "content_filter", "aborted"):
                raise AgentError("模型未能完成回答，请换一种问法重试。")
            calls = message.get("tool_calls") or []
            if calls:
                if not isinstance(calls, list) or len(used) + len(calls) > MAX_TOOLS:
                    raise AgentError("Agent 工具调用次数已达上限。")
                messages.append({"role": "assistant", "content": message.get("content"),
                                 "tool_calls": calls})
                for call in calls:
                    tool_message, result = _call_tool(call)
                    messages.append(tool_message)
                    if result:
                        used.append(call["function"]["name"])
                        sources.extend(source for source in result.sources if source not in sources)
                        if selected is None or result.intent == "project_plan":
                            selected = result
                        if round_number == 0 and len(calls) == 1:
                            answer = answers.verified_answer(fixed_query, call, result, demo_day)
                            if answer is not None:
                                return response(answer, 'verified_template')
                continue
            answer = message.get("content")
            if not selected or not isinstance(answer, str) or not answer.strip():
                raise AgentError("模型没有给出有数据依据的回答，请重试。")
            return response(answer.strip(), 'model')
        raise AgentError("Agent 工具调用轮次已达上限，请缩小问题范围。")
    finally:
        _model_slots.release()
