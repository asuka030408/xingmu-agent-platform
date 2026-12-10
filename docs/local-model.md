# 使用已微调的本地模型

本仓库发布了真实训练完成的 **Qwen2.5-1.5B-Instruct BF16 LoRA v2**。无需自己重新训练。模型负责提出查询工具，程序校验参数并展示真实只读结果；本地模式不调用 DeepSeek。

## 获取权重

从 [v0.2.1 Release](https://github.com/asuka030408/xingmu-agent-platform/releases/tag/v0.2.1) 下载 `xingmu-qwen2.5-1.5b-lora-v2.zip`，或在仓库根目录运行：

```powershell
python local_ai/download_adapter.py
```

下载器使用 Python 标准库，校验压缩包及每个文件的 SHA256，安装到 `models/xingmu-qwen2.5-1.5b-lora-v2/`。已有目录内容不同则拒绝覆盖。Windows便携Python缺少证书链时会改用系统`curl.exe`及系统证书校验，不关闭TLS验证。压缩包约4MB；包含适配器权重、配置、训练来源和模型说明。

这是 LoRA 适配器，需要同时加载原始基座：[Qwen/Qwen2.5-1.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct)，固定 revision 为 `989aa7980e4cf806f80c7fef2b1adb7bc71aa306`。默认首次运行会从 Hugging Face 获取并缓存基座，因此仍需下载约 3 GB 的基座文件。Release 不重复分发完整基座。

v2 已包含从 v1 继续训练的参数，**只加载基座 + v2**，不要叠加两个适配器。PEFT 所需权重及配置结构见 [官方说明](https://huggingface.co/docs/peft/developer_guides/checkpoint)。

## 环境与启动

已测试环境：Windows 上的项目数据库和工具环境，加 WSL2 的 CUDA 推理环境；RTX 3060 Laptop 6GB，BF16、不使用 4bit 量化。推理使用 Transformers + PEFT，不要求安装 LLaMA-Factory；训练使用的框架和版本保存在权重包 `provenance.json`。

1. 先按主 README 准备项目的 Windows `.venv`、依赖和数据库。已有数据库无需重新初始化；`setup_demo.py` 会重置演示数据库。
2. 在 WSL 中进入这个仓库的挂载路径，安装模型环境：

```bash
python3 -m venv ~/.venvs/xingmu-model
source ~/.venvs/xingmu-model/bin/activate
python -m pip install torch==2.6.0 --index-url https://download.pytorch.org/whl/cu124
python -m pip install -r local_ai/requirements.txt
python local_ai/download_adapter.py
bash local_ai/start_cli.sh
```

脚本会使用 `~/.venvs/xingmu-model`，也可通过 `XINGMU_MODEL_PYTHON` 指定已有推理环境的 Python。安装好该环境后，Windows 用户也可以双击根目录的 `run-local-ai.cmd`；退出后不额外保留空终端。

模型在 WSL 运行，工具通过仓库相对路径找到 Windows `.venv/Scripts/python.exe` 和现有数据库。仓库不必放在特定盘符。工具 Python 也可用 `--tool-python` 或 `XINGMU_TOOL_PYTHON` 指定；原生 Linux 部署还需自行准备项目的数据库与工具环境。

已有本地基座时可以跳过基座下载：

```bash
bash local_ai/start_cli.sh --base-model /你的模型目录/Qwen2.5-1.5B-Instruct --offline
```

单次查询后自动退出：

```bash
bash local_ai/start_cli.sh --question '默认演示日上海LED-P3库存'
```

交互示例：`业务总览`、`默认演示日上海LED-P3库存`、`杭州呢？`、`XM-2026-003的外租缺口和增量费用`。输入 `/clear` 清除上下文、`/exit` 退出。问题、模型原始提议、实际调用和工具结果保存在本机 `local_ai/logs/`，不随代码上传。

## 两个入口的区别

| 入口 | 使用的模型 | DeepSeek 调用 |
| --- | --- | --- |
| `run.cmd` / 网页 | DeepSeek，固定结果可由程序展示 | 有 |
| `run-local-ai.cmd` / `local_ai/start_cli.sh` | 本次发布的 1.5B + LoRA v2 | 无 |

网页省 API 功能与本地微调模型入口都保留。当前没有把 1.5B 悄悄设置成网页的默认模型。

## 能力与限制

训练为 BF16 普通 LoRA：rank 8、alpha 16、`q_proj/v_proj`，可训练参数 1,089,536。v2 数据为 1,231 条训练、160 条验证、160 条测试；继续训练两轮、308 步。

原训练环境的测试：工具选择及参数 157/159；已给正确工具结果后的完整 JSON 31/40；已知项目快照的工具选择加完整 JSON 9/20。原带程序校验的只读流程为 46/46。后者包含程序补全/校验与格式化，不能称为模型自身 100% 准确率；合成和已知回归题也不能证明生产效果。

本地助手仅支持五个只读工具；不会预订设备、执行 SQL 或读取密钥。复杂问法仍可能无法完成，结果不可靠时应追问。模型不能独立替代完整数据中台，也没有天气、合同或外部实时数据工具。

分享模型必须提供真实适配器文件，只有模型名或这份说明无法复现训练后的参数。重新微调或修改推理提示词后，请重新验证。
