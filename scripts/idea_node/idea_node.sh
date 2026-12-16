#!/bin/bash
# IdeaNode Qwen pipeline launcher — runs inside the venv that owns the ASR stack.
set -uo pipefail

VENV="${HOME}/venvs/whisper_turbo_stt"
ENTRY="${HOME}/DOTfiles/scripts/idea_node/idea_node.py"

if [[ ! -x "${VENV}/bin/python" ]]; then
    echo "idea-node: venv missing at ${VENV}" >&2
    exit 78
fi

export CUDA_VISIBLE_DEVICES=0
export PYTHONUNBUFFERED=1

exec "${VENV}/bin/python" "${ENTRY}" "$@"
