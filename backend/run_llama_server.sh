#!/usr/bin/env bash
# Launch the local llama.cpp verdict server.
# Reads backend/.env, so LLM_*, LLAMA_SERVER_BIN, LLAMA_MODEL_PATH, LLAMA_NGPU_LAYERS, etc. apply.
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [[ -f "$HERE/.env" ]]; then
  # Load defaults from .env without overriding variables already set in the shell.
  while IFS='=' read -r key value || [[ -n "$key" ]]; do
    [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    if [[ -z "${!key+x}" ]]; then
      value="${value%\"}"; value="${value#\"}"
      value="${value%\'}"; value="${value#\'}"
      export "$key=$value"
    fi
  done < "$HERE/.env"
fi

BIN="${LLAMA_SERVER_BIN:-$HOME/llama.cpp/build-cuda/bin/llama-server}"
MODEL="${LLAMA_MODEL_PATH:-$HOME/AI/models/omnicoder/omnicoder-9b-q4_k_m.gguf}"
HOST="${LLAMA_HOST:-127.0.0.1}"
PORT="${LLAMA_PORT:-8080}"
NGL="${LLAMA_NGPU_LAYERS:-auto}"
CTX="${LLAMA_CTX_SIZE:-8192}"
THREADS="${LLAMA_THREADS:-8}"

if [[ ! -x "$BIN" ]]; then
  echo "[llama] server binary not found or not executable: $BIN" >&2
  exit 1
fi
if [[ ! -f "$MODEL" ]]; then
  echo "[llama] model file not found: $MODEL" >&2
  exit 1
fi

if [[ "$NGL" == "auto" ]]; then
  if command -v nvidia-smi >/dev/null 2>&1; then
    free_mb="$(nvidia-smi --query-gpu=memory.free --format=csv,noheader,nounits -i 0 2>/dev/null | head -n1 | tr -d ' ' || true)"
  else
    free_mb=""
  fi
  if [[ "$free_mb" =~ ^[0-9]+$ ]]; then
    # 6 GB card: reserve ~1.8 GB for classifier + EasyOCR models and ~0.5 GB slack.
    # Roughly 235 MiB VRAM per offloaded layer including buffers/context on this model.
    budget=$(( free_mb - 1800 - 512 ))
    if (( budget <= 0 )); then
      NGL=0
    else
      NGL=$(( budget / 235 ))
      (( NGL > 30 )) && NGL=30
    fi
    echo "[llama] GPU free ${free_mb} MiB -> --n-gpu-layers ${NGL} (auto)" >&2
  else
    echo "[llama] Could not read GPU free memory; using --n-gpu-layers 0 (CPU)." >&2
    NGL=0
  fi
fi

if [[ ! "$NGL" =~ ^[0-9]+$ ]]; then
  echo "[llama] LLAMA_NGPU_LAYERS must be 'auto' or a non-negative integer, got: $NGL" >&2
  exit 1
fi

args=(
  --model "$MODEL"
  --alias "${LLM_MODEL:-omnicoder-9b}"
  --host "$HOST"
  --port "$PORT"
  --ctx-size "$CTX"
  --n-gpu-layers "$NGL"
  --parallel 1
  --threads "$THREADS"
)
if [[ -n "${LLAMA_SERVER_ARGS:-}" ]]; then
  # shellcheck disable=SC2206
  extra=(${LLAMA_SERVER_ARGS})
  args+=("${extra[@]}")
fi

exec "$BIN" "${args[@]}"
