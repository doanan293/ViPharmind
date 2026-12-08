from __future__ import annotations

import importlib.util
import os
from pathlib import Path

WORKSPACE_ROOT_ENV = "PHARMA_LAB_ROOT"


class ConfigurationError(RuntimeError):
    """Raised when the corpus workspace cannot be resolved."""


def resolve_workspace_root(explicit: Path | None = None) -> Path:
    if explicit is not None:
        candidate = Path(explicit).expanduser().resolve()
    elif configured := os.environ.get(WORKSPACE_ROOT_ENV):
        candidate = Path(configured).expanduser().resolve()
    else:
        search_roots = [Path.cwd().resolve(), *Path.cwd().resolve().parents]
        search_roots.extend(Path(__file__).resolve().parent.parents)
        candidate = next(
            (root for root in search_roots if (root / "pyproject.toml").is_file()),
            None,
        )
        if candidate is None:
            raise ConfigurationError(
                "Could not find a corpus workspace containing pyproject.toml"
            )
    if not (candidate / "pyproject.toml").is_file():
        raise ConfigurationError(f"Corpus workspace is invalid: {candidate}")
    return candidate


PROJECT_ROOT = resolve_workspace_root()
# The importable source tree, which differs from PROJECT_ROOT/src when the data
# workspace is another checkout (PHARMA_LAB_ROOT).
SOURCE_ROOT = Path(__file__).resolve().parents[2]
# The directory that holds the installed backend package, bundled into e2e kernels.
_BACKEND_SPEC = importlib.util.find_spec("pharma_agent")
BACKEND_SOURCE_ROOT = (
    Path(_BACKEND_SPEC.origin).resolve().parents[1]
    if _BACKEND_SPEC is not None and _BACKEND_SPEC.origin is not None
    else None
)
DATA_DIR = PROJECT_ROOT / "data"

SOURCES_DIR = DATA_DIR / "sources"
LEAFLETS_DIR = SOURCES_DIR / "leaflets"
LEAFLETS_MANIFEST_PATH = LEAFLETS_DIR / "manifest.json"
FORMULARY_PDF_PATH = SOURCES_DIR / "duoc-thu-quoc-gia-viet-nam.pdf"
SOURCES_CURATION_DIR = SOURCES_DIR / "curation"

CORPUS_DIR = DATA_DIR / "corpus"
RAG_FINAL_DIR = CORPUS_DIR / "rag-final"
RAG_FINAL_SECTIONS_PATH = RAG_FINAL_DIR / "sections.jsonl"
BUNDLE_DIR = CORPUS_DIR / "formulary"

EVALUATION_DIR = DATA_DIR / "evaluation"
GOLD_DIR = EVALUATION_DIR / "gold"
RUNS_DIR = EVALUATION_DIR / "runs"
E2E_DIR = EVALUATION_DIR / "e2e"
GOLDEN_E2E_PATH = E2E_DIR / "golden_e2e.jsonl"
E2E_AUTHORING_DIR = E2E_DIR / "authoring"
E2E_RUNS_DIR = E2E_DIR / "runs"
DECISION_CALIBRATION_DIR = EVALUATION_DIR / "calibration"

CACHE_DIR = DATA_DIR / "cache"
TEXT_EMBEDDING_CACHE_DIR = CACHE_DIR / "text_embeddings"
QUERY_EMBEDDING_CACHE_DIR = CACHE_DIR / "query_embeddings"
RERANK_SCORE_CACHE_DIR = CACHE_DIR / "rerank_scores"
KAGGLE_PROFILE_DIR = CACHE_DIR / "kaggle_profiles"
LOCAL_PROFILE_DIR = CACHE_DIR / "local_profiles"

WORK_DIR = DATA_DIR / "work"
BUILD_WORK_DIR = WORK_DIR / "build"
LOCK_DIR = WORK_DIR / "locks"
LOGS_DIR = WORK_DIR / "logs"
TEXT_INTERIM_DIR = BUILD_WORK_DIR / "text"
RAG_INTERIM_DIR = BUILD_WORK_DIR / "rag"
CANONICAL_INTERIM_DIR = BUILD_WORK_DIR / "canonical"
LEAFLET_MARKDOWN_INTERIM_DIR = BUILD_WORK_DIR / "leaflet_markdown"
BUNDLE_EMBED_WORK_DIR = WORK_DIR / "bundle-embed"
EVALUATION_CHUNKS_PATH = WORK_DIR / "evaluation-chunks" / "chunks.jsonl"

# The repository root: compose is run with it as the project directory, so the compose
# files' relative paths and the root .env resolve there.
REPO_ROOT = PROJECT_ROOT.parents[1]
COMPOSE_DIR = REPO_ROOT / "devops" / "compose"
# The backend's operations scripts, bundled with it into e2e kernels.
BACKEND_SCRIPTS_ROOT = REPO_ROOT / "services" / "backend" / "scripts"
COMPOSE_FILE = COMPOSE_DIR / "compose.yaml"
# The llama.cpp embedding and reranker servers live in this override of compose.yaml.
LOCAL_MODELS_COMPOSE_FILE = COMPOSE_DIR / "compose.local-models.yaml"
LOCAL_MODELS_COMPOSE_FILES = (COMPOSE_FILE, LOCAL_MODELS_COMPOSE_FILE)
GGUF_ROOT = REPO_ROOT / "ai-models" / "gguf"
BACKEND_ENV_FILE = REPO_ROOT / "services" / "backend" / ".env"


def run_dir(run: str) -> Path:
    return RUNS_DIR / run


def e2e_run_dir(run: str) -> Path:
    return E2E_RUNS_DIR / run
