#!/bin/bash
# IdeaNode worker launcher — always run from the venv that owns the ASR stack.
set -uo pipefail

VENV="${HOME}/venvs/whisper_turbo_stt"
WORKER="${HOME}/DOTfiles/scripts/idea_node/worker.py"

if [[ ! -x "${VENV}/bin/python" ]]; then
    echo "idea-node: venv missing at ${VENV}" >&2
    exit 78
fi

export CUDA_VISIBLE_DEVICES=0
export PYTHONUNBUFFERED=1

exec "${VENV}/bin/python" "${WORKER}" "$@"
