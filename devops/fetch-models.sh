#!/usr/bin/env bash
# Download the GGUF files that devops/compose/compose.local-models.yaml and lab/pharma-lab/demo/demo_stack.sh load, pinned
# to the Hugging Face commit and sha256 in docs/superpowers/specs/2026-11-15-evaluation-design.md (phụ lục E) section 5.
#
#   devops/fetch-models.sh                 every model below (about 9.2 GB)
#   devops/fetch-models.sh embedding-4b    only the named models
#
# Models:
#   embedding-4b    qwen3-embedding-4b-q8_0.gguf          devops/compose/compose.local-models.yaml default
#   reranker-0.6b   qwen3-reranker-0.6b-q8_0-vimed.gguf   lab/pharma-lab/demo/demo_stack.sh default
#   reranker-4b     qwen3-reranker-4b-q8_0-vimed.gguf     devops/compose/compose.local-models.yaml default
#
# The rerankers get the Vietnamese medical rerank instruction (evaluation.md, "Reranker Qwen3
# với instruction tiếng Việt y tế"); every file is checked against its documented sha256. A file
# already in place with the right sha256 is skipped. Needs curl, sha256sum and uv.
# Variables: GGUF_DIR (default ./ai-models/gguf).
set -euo pipefail

cd "$(dirname "$0")/.."

GGUF_DIR="${GGUF_DIR:-./ai-models/gguf}"
DOWNLOADS="$GGUF_DIR/../downloads"
mkdir -p "$GGUF_DIR" "$DOWNLOADS"

# name: repo commit source-file source-sha256 target-file target-sha256
spec() {
  case "$1" in
    embedding-4b) echo "Qwen/Qwen3-Embedding-4B-GGUF f4602530db1d980e16da9d7d3a70294cf5c190be" \
      "Qwen3-Embedding-4B-Q8_0.gguf b60ae5ce2dd6a0b77f82cadf21def1f310a3e10cde380ad0081b07a9d416949d" \
      "qwen3-embedding-4b-q8_0.gguf b60ae5ce2dd6a0b77f82cadf21def1f310a3e10cde380ad0081b07a9d416949d" ;;
    reranker-0.6b) echo "ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF a02f48bb4f057028298c21fa033da2b30d7742d5" \
      "qwen3-reranker-0.6b-q8_0.gguf 22c9979ce4fbcdc5acdc310c6641c32797eff1aa980b8f7a2db8a8ea23429a48" \
      "qwen3-reranker-0.6b-q8_0-vimed.gguf ec7dc43df4b778258631125d3366d1b4bc8543d9594fbd02650a0332db95180e" ;;
    reranker-4b) echo "Voodisss/Qwen3-Reranker-4B-GGUF-llama_cpp 1b452c803342e73ac3644551b727dfd51a09fd5b" \
      "Qwen3-Reranker-4B.Q8_0.gguf 102ac400d68f02877c2fdfecf0732872652298448352b6faf28ec7f8dca8c913" \
      "qwen3-reranker-4b-q8_0-vimed.gguf 424c3a97b813b53760ffce9fe266fc85cc092c215a5adfef543200f7bde5e526" ;;
    *) echo "unknown model: $1 (embedding-4b, reranker-0.6b, reranker-4b)" >&2; return 1 ;;
  esac
}

verify() {
  echo "$2  $1" | sha256sum -c --quiet -
}

# Write the rerank chat templates with the Vietnamese medical instruction (evaluation.md §5).
vimed_templates() {
  uv run --no-project --with gguf==0.19.0 python - "$1" "$2" <<'EOF'
import json
import sys

from gguf import GGUFReader

ORIGINAL = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on "
    'the Query and the Instruct provided. Note that the answer can only be "yes" or '
    '"no".<|im_end|>\n<|im_start|>user\n<Instruct>: Given a web search query, retrieve '
    "relevant passages that answer the query\n<Query>: {query}\n<Document>: {document}"
    "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
)
OLD_LINE = "<Instruct>: Given a web search query, retrieve relevant passages that answer the query\n"
NEW_LINE = "<Instruct>: Given a Vietnamese medical retrieval query, retrieve relevant passages that answer the query\n"

source, output = sys.argv[1], sys.argv[2]
fields = GGUFReader(source).fields
if fields["tokenizer.chat_template.rerank"].contents() != ORIGINAL:
    raise SystemExit(f"STOP: {source} does not carry the original rerank template")
templates = [
    {"name": "default", "template": fields["tokenizer.chat_template"].contents()},
    {"name": "rerank", "template": ORIGINAL.replace(OLD_LINE, NEW_LINE)},
]
with open(output, "w", encoding="utf-8") as handle:
    json.dump(templates, handle, ensure_ascii=False)
EOF
}

fetch() {
  local repo commit source source_sha target target_sha
  read -r repo commit source source_sha target target_sha <<<"$(spec "$1")"
  if [ -f "$GGUF_DIR/$target" ] && verify "$GGUF_DIR/$target" "$target_sha" 2>/dev/null; then
    echo "$target: present"
    return
  fi
  local download="$DOWNLOADS/$source"
  if ! { [ -f "$download" ] && verify "$download" "$source_sha" 2>/dev/null; }; then
    echo "$target: downloading $repo/$source"
    curl -fL --retry 5 -C - -o "$download" "https://huggingface.co/$repo/resolve/$commit/$source"
    verify "$download" "$source_sha"
  fi
  case "$target" in
    *-vimed.gguf)
      local templates="$DOWNLOADS/${target%.gguf}.chat-templates.json"
      vimed_templates "$download" "$templates"
      rm -f "$GGUF_DIR/$target"
      uv run --no-project --with gguf==0.19.0 gguf-new-metadata \
        --chat-template "$(cat "$templates")" "$download" "$GGUF_DIR/$target"
      ;;
    *) mv "$download" "$GGUF_DIR/$target" ;;
  esac
  verify "$GGUF_DIR/$target" "$target_sha"
  echo "$target: ok"
}

if [ "$#" -eq 0 ]; then
  set -- embedding-4b reranker-0.6b reranker-4b
fi
for model in "$@"; do
  spec "$model" >/dev/null
done
for model in "$@"; do
  fetch "$model"
done
echo "models in $GGUF_DIR; downloads kept in $DOWNLOADS (delete them to free space)"
