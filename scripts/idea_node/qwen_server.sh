#!/bin/bash
# Warm Qwen3-ASR server launcher — always run from the venv that owns the ASR stack.
set -uo pipefail

VENV="${HOME}/venvs/whisper_turbo_stt"
DIR="${HOME}/DOTfiles/scripts/idea_node"

if [[ ! -x "${VENV}/bin/python" ]]; then
    echo "qwen-server: venv missing at ${VENV}" >&2
    exit 78
fi

export CUDA_VISIBLE_DEVICES=0
export PYTHONUNBUFFERED=1
cd "${DIR}"
exec "${VENV}/bin/python" "${DIR}/qwen_server.py"
