#!/usr/bin/env bash
# Local demo stack: Postgres, Qdrant, backend, frontend and nginx, the LLM through the Gemini
# proxy, embedding and reranker on this machine with llama.cpp. Web: http://localhost:8080.
#
#   lab/pharma-lab/demo/demo_stack.sh up        build, start, wait until healthy, import the corpus if missing
#   lab/pharma-lab/demo/demo_stack.sh status    service health
#   lab/pharma-lab/demo/demo_stack.sh logs [S]  logs of every service or of S (e.g. backend)
#   lab/pharma-lab/demo/demo_stack.sh exec S CMD run CMD in service S (e.g. exec backend python scripts/check.py)
#   lab/pharma-lab/demo/demo_stack.sh reset-db  drop user data: fresh Postgres and Qdrant, corpus imported again
#   lab/pharma-lab/demo/demo_stack.sh down      stop and remove the containers (volumes stay)
#
# The corpus import only loads the bundle's precomputed vectors; nothing is embedded again.
# Variables: GGUF_DIR (default ./ai-models/gguf, filled by devops/fetch-models.sh),
# PHARMA_DATA_DIR (default ./lab/pharma-lab/data), DEMO_RERANKER (GGUF file name of the reranker, or none).
set -euo pipefail

cd "$(dirname "$0")/../../.."

# The root .env (see .env.example) fills variables the shell does not set, as docker compose does.
if [ -f .env ]; then
  while IFS='=' read -r key value; do
    case "$key" in '' | \#*) continue ;; esac
    [ -n "${!key+set}" ] || export "$key=$value"
  done <.env
fi

export GGUF_DIR="${GGUF_DIR:-$PWD/ai-models/gguf}"
export PHARMA_DATA_DIR="${PHARMA_DATA_DIR:-$PWD/lab/pharma-lab/data}"
# `none` turns reranking off (hybrid RRF only): on this CPU (about 100 tokens/s for a 0.6B
# model) one rerank round of 15 passages takes minutes, past the 90 s turn deadline.
DEMO_RERANKER="${DEMO_RERANKER:-none}"
if [ "$DEMO_RERANKER" = none ]; then
  export LLAMA_RERANKER_PROTOCOL=none
  DEMO_RERANKER=qwen3-reranker-0.6b-q8_0-vimed.gguf
fi
export LLAMA_RERANKER_MODEL="$DEMO_RERANKER"
# qwen3-reranker-0.6b-q8_0-vimed.gguf -> qwen3-reranker:0.6b-q8_0
name="${DEMO_RERANKER%-vimed.gguf}"
name="${name%.gguf}"
export LLAMA_RERANKER_MODEL_NAME="${name/qwen3-reranker-/qwen3-reranker:}"

PROJECT=vipharmind-demo
compose() {
  docker compose -p "$PROJECT" --project-directory . \
    -f devops/compose/compose.yaml -f devops/compose/compose.llm-proxy.yaml \
    -f devops/compose/compose.local-models.yaml -f devops/compose/compose.demo.yaml "$@"
}

# One-off backend containers: the long-running backend only turns healthy once the corpus exists.
backend_once() {
  compose run --rm --no-deps -T backend "$@"
}

up() {
  compose build
  compose up -d --wait postgres qdrant llama-embedding llama-reranker cli-proxy-api
  backend_once python scripts/migrate.py
  if ! backend_once python scripts/check.py >/dev/null 2>&1; then
    echo "importing the corpus (precomputed vectors only)"
    backend_once python scripts/corpus.py import /data/corpus/formulary --collection formulary --publish
  fi
  compose up -d --wait
  compose exec -T backend python scripts/check.py
  echo "ready: http://localhost:${WEB_PORT:-8080}"
}

case "${1:-}" in
  up) up ;;
  status) compose ps --format 'table {{.Service}}\t{{.Status}}' ;;
  logs) shift; compose logs --no-color "$@" ;;
  exec) shift; compose exec -T "$@" ;;
  reset-db)
    compose stop backend frontend nginx
    compose rm -f -s postgres qdrant
    docker volume rm -f "${PROJECT}_postgres_data" "${PROJECT}_qdrant_data" >/dev/null
    up
    ;;
  down) compose down ;;
  *) sed -n '2,14p' "$0"; exit 2 ;;
esac
