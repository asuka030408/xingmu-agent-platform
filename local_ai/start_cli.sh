#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if [[ -f "$HOME/.venvs/xingmu-model/bin/activate" ]]; then
  source "$HOME/.venvs/xingmu-model/bin/activate"
fi
MODEL_PYTHON=${XINGMU_MODEL_PYTHON:-python3}
export TOKENIZERS_PARALLELISM=false
export PYTORCH_CUDA_ALLOC_CONF=expandable_segments:False
exec "$MODEL_PYTHON" -u "$SCRIPT_DIR/local_cli.py" "$@"
