"""Run the existing read-only tools in the project's configured Python environment."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from domain import validate


def bridge_command(root):
    project = root.parent
    override = os.environ.get('XINGMU_TOOL_PYTHON')
    windows_python = project / '.venv' / 'Scripts' / 'python.exe'
    native_python = project / '.venv' / 'bin' / 'python'
    in_wsl = 'microsoft' in platform.release().lower()
    if override:
        executable = override
    elif windows_python.exists() and (os.name == 'nt' or in_wsl):
        executable = str(windows_python)
    elif native_python.exists():
        executable = str(native_python)
    else:
        executable = sys.executable
    script = root / 'bridge_windows.py'
    if os.name != 'nt' and str(executable).lower().endswith('.exe'):
        if not in_wsl:
            raise RuntimeError('Windows工具环境只能从Windows或WSL运行；请配置XINGMU_TOOL_PYTHON。')
        script_argument = subprocess.check_output(['wslpath', '-w', str(script)], text=True).strip()
    else:
        script_argument = str(script)
    return [executable, script_argument]


class BridgeClient:
    def __init__(self):
        root = Path(__file__).resolve().parent
        logs = Path(os.environ.get('XINGMU_LOG_DIR', str(root / 'logs')))
        logs.mkdir(parents=True, exist_ok=True)
        self.errors = (logs / 'bridge-errors.log').open('a', encoding='utf-8')
        self.process = subprocess.Popen(
            bridge_command(root), cwd=str(root.parent), stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=self.errors, text=True, encoding='utf-8', bufsize=1)

    def execute(self, name, args):
        call = {'name': name, 'arguments': args}
        if not validate(call):
            raise ValueError('参数未通过只读白名单校验')
        self.process.stdin.write(json.dumps(call, ensure_ascii=False) + '\n')
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError('只读桥接已退出，请检查项目Python环境和数据库配置。')
        return json.loads(line)

    def close(self):
        if self.process.poll() is None:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                self.process.wait(timeout=5)
        self.errors.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


if __name__ == '__main__':
    with BridgeClient() as bridge:
        print(json.dumps(bridge.execute('get_overview', {}), ensure_ascii=False))
