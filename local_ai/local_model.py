"""Portable Transformers/PEFT inference using the published, unquantized LoRA."""
import json
from pathlib import Path
import time
from domain import SPECS

BASE_MODEL = 'Qwen/Qwen2.5-1.5B-Instruct'
BASE_REVISION = '989aa7980e4cf806f80c7fef2b1adb7bc71aa306'


def chat_messages(messages, prompt):
    result = [{'role': 'system', 'content': prompt}]
    for item in messages:
        role, content = item['role'], item['content']
        if role == 'function':
            call = json.loads(content)
            result.append({'role': 'assistant', 'content': None, 'tool_calls': [
                {'type': 'function', 'function': call}]})
        elif role == 'observation':
            result.append({'role': 'tool', 'content': content})
        elif role in ('user', 'assistant'):
            result.append({'role': role, 'content': content})
        else:
            raise ValueError('Unsupported conversation role: ' + role)
    return result


class LocalModel:
    def __init__(self, adapter, base_model=BASE_MODEL, *, offline=False):
        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer
        if not torch.cuda.is_available() or not torch.cuda.is_bf16_supported():
            raise RuntimeError('本版本需要支持BF16的CUDA显卡；建议使用WSL2和至少6GB显存。')
        adapter = Path(adapter).expanduser().resolve()
        if not (adapter / 'adapter_model.safetensors').is_file():
            raise RuntimeError('未找到LoRA权重，请先运行 python local_ai/download_adapter.py')
        options = {'local_files_only': offline, 'trust_remote_code': False}
        if base_model == BASE_MODEL:
            options['revision'] = BASE_REVISION
        self.tokenizer = AutoTokenizer.from_pretrained(base_model, **options)
        base = AutoModelForCausalLM.from_pretrained(
            base_model, torch_dtype=torch.bfloat16, device_map={'': 'cuda:0'},
            attn_implementation='sdpa', **options)
        self.model = PeftModel.from_pretrained(base, str(adapter), is_trainable=False).eval()
        self.actual = {
            'embedding_dtype': str(self.model.get_input_embeddings().weight.dtype),
            'is_loaded_in_4bit': bool(getattr(self.model, 'is_loaded_in_4bit', False)),
            'quantization_method': str(getattr(self.model, 'quantization_method', None)),
            'adapter': str(adapter), 'base_model': base_model, 'runtime': 'transformers+peft'}
        assert self.actual['embedding_dtype'] == 'torch.bfloat16' and not self.actual['is_loaded_in_4bit']
        assert getattr(self.model, 'quantization_method', None) is None
        self.last = {}
        print('INFERENCE_BF16_VERIFIED', json.dumps(self.actual, ensure_ascii=False), flush=True)

    def generate(self, messages, prompt, max_new_tokens=256):
        import torch
        started = time.monotonic()
        inputs = self.tokenizer.apply_chat_template(
            chat_messages(messages, prompt), tools=SPECS, add_generation_prompt=True,
            return_dict=True, return_tensors='pt').to(self.model.device)
        prompt_tokens = inputs['input_ids'].shape[1]
        if prompt_tokens + max_new_tokens > 12000:
            raise RuntimeError('本地对话过长，请使用/clear后拆分问题。')
        with torch.inference_mode():
            output = self.model.generate(
                **inputs, do_sample=False, max_new_tokens=max_new_tokens,
                repetition_penalty=1.0, pad_token_id=self.tokenizer.eos_token_id)
        generated = output[0, prompt_tokens:]
        text = self.tokenizer.decode(generated, skip_special_tokens=True)
        self.last = {'seconds': time.monotonic() - started, 'prompt_tokens': prompt_tokens,
                     'output_tokens': len(generated),
                     'finish_reason': 'length' if len(generated) >= max_new_tokens else 'stop'}
        return text
