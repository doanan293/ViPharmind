"""The lab's settings: the subset of the backend settings the lab reads, under `LAB_*`.

The nested shape follows the backend `Settings` (`llm`, `retrieval`, `qdrant`, `langfuse`)
and the defaults are the backend's effective values (code defaults merged with its
`settings.yaml`), so a lab run without overrides behaves like the backend with its
defaults. The per-turn budget and the guard thresholds sit under `agent`.
"""

from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from pharma_lab.common.roles import LlmRole

Provider = Literal["openai", "systemone"]
# The reasoning levels an OpenAI-compatible chat server accepts; `None` leaves it unset.
ReasoningEffort = (
    Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"] | None
)

_PACKAGE_DIR = Path(__file__).resolve().parent


def repo_env_file() -> Path | None:
    """The repository's root `.env` path, found by walking up to the directory with `uv.lock`.

    None when the package is not inside the repository (a Kaggle kernel gets its
    environment from the process instead).
    """
    for directory in _PACKAGE_DIR.parents:
        if (directory / "uv.lock").is_file():
            return directory / ".env"
    return None


class LlmEndpoint(BaseModel):
    """One LLM endpoint as configured; unset fields fall back to the default."""

    # "openai": any OpenAI-compatible chat server. "systemone": TypeSafe's decision model
    # (POST /v1/systemone), which only the guard and judge roles can use.
    provider: Provider | None = None
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    # Sent only when set: many OpenAI-compatible servers reject the parameter.
    reasoning_effort: ReasoningEffort = None
    # Provider-specific request fields passed as the OpenAI SDK's extra_body, e.g.
    # {"reasoning": {"enabled": false}} on OpenRouter, or
    # {"chat_template_kwargs": {"enable_thinking": false}} for Qwen on vLLM.
    extra_body: dict[str, Any] | None = None
    # Output cap per call, sent only when set: a thinking model spends it on reasoning too.
    max_output_tokens: int | None = Field(default=None, ge=1)
    # OpenAI takes max_completion_tokens; OpenRouter and vLLM document max_tokens.
    max_tokens_param: Literal["max_completion_tokens", "max_tokens"] | None = None


class ResolvedEndpoint(BaseModel):
    """An endpoint with the default filled in: what a role actually calls."""

    model_config = ConfigDict(frozen=True)

    provider: Provider = "openai"
    base_url: str | None
    api_key: str
    model: str
    reasoning_effort: ReasoningEffort = None
    extra_body: dict[str, Any] | None = None
    max_output_tokens: int | None = None
    max_tokens_param: Literal["max_completion_tokens", "max_tokens"] = (
        "max_completion_tokens"
    )


class LlmSettings(BaseModel):
    """The default LLM endpoint, per-role overrides and call limits (seconds)."""

    default: LlmEndpoint = Field(default_factory=LlmEndpoint)
    roles: dict[LlmRole, LlmEndpoint] = Field(default_factory=dict)
    timeout_seconds: float = 60.0
    max_retries: int = 2
    # The decision model answers in well under a second; a stuck call must give up long
    # before the turn deadline so the guard and judge can fail open (TypeSafe SDK
    # defaults: 10 s per request, 30 s with retries).
    decision_timeout_seconds: float = 10.0
    decision_total_seconds: float = 30.0

    @property
    def configured(self) -> bool:
        """Whether every role has an API key, from the default or its own override."""
        return bool(self.default.api_key) or all(
            (self.roles.get(role) or LlmEndpoint()).api_key for role in LlmRole
        )

    def resolve(self, role: LlmRole) -> ResolvedEndpoint:
        """The endpoint `role` calls: its override over the default.

        Raises:
            ValueError: When the role has no API key or no model.
        """
        override = self.roles.get(role) or LlmEndpoint()
        api_key = override.api_key or self.default.api_key
        if not api_key:
            raise ValueError(
                f"no api_key for LLM role {role.value}: set LAB_LLM__DEFAULT__API_KEY (PHARMA_* is not read here)"
            )
        model = override.model or self.default.model
        if not model:
            raise ValueError(
                f"no model for LLM role {role.value}: set LAB_LLM__DEFAULT__MODEL "
                f"or LAB_LLM__ROLES__{role.name}__MODEL"
            )
        return ResolvedEndpoint(
            provider=override.provider or self.default.provider or "openai",
            base_url=override.base_url or self.default.base_url,
            api_key=api_key,
            model=model,
            reasoning_effort=override.reasoning_effort or self.default.reasoning_effort,
            extra_body=override.extra_body or self.default.extra_body,
            max_output_tokens=override.max_output_tokens
            or self.default.max_output_tokens,
            max_tokens_param=override.max_tokens_param
            or self.default.max_tokens_param
            or "max_completion_tokens",
        )

    def decision_roles(self) -> frozenset[LlmRole]:
        """The roles served by the systemone decision model.

        Raises:
            ValueError: When a role has no API key or no model.
        """
        return frozenset(
            role for role in LlmRole if self.resolve(role).provider == "systemone"
        )


class EmbeddingSettings(BaseModel):
    """The OpenAI-compatible embedding endpoint and its model."""

    base_url: str = "http://localhost:11434/v1"
    api_key: str = "llama"
    model: str = "qwen3-embedding:4b-q8_0"
    dimension: int = 2560
    timeout_seconds: float = 60.0
    max_retries: int = Field(default=2, ge=0)


class RerankSettings(BaseModel):
    """The reranker endpoint and how many candidates it scores."""

    protocol: Literal["native_rerank", "none"] = "native_rerank"
    base_url: str = "http://localhost:11435"
    api_key: str | None = None
    model: str = "qwen3-reranker:4b-q8_0"
    top_n: int = 5
    # Candidates scored per search round, taken round-robin across queries by fused rank.
    # A single query (candidate_k=20) is scored in full, like the evaluation.
    max_candidates: int = Field(default=40, ge=1)
    timeout_seconds: float = 120.0
    # Concurrent /v1/rerank requests; each carries a whole search round.
    max_concurrent: int = Field(default=2, ge=1)


class RetrievalSettings(BaseModel):
    """Search over Qdrant and the corpus: modes, fusion and candidate counts."""

    # Alias of the physical collection chunks_<embedding model slug>.
    qdrant_collection: str = "chunks_current"
    # Scope of runs without a user (evaluation harness, CLI ask/check).
    collections: list[str] = Field(default_factory=lambda: ["formulary"])
    # bm25 = sparse only with no query embedding (evaluation baseline).
    mode: Literal["hybrid", "dense", "bm25"] = "hybrid"
    prefetch_k: int = 50
    rrf_k: int = 2
    candidate_k: int = 20
    max_concurrent_searches: int = 3
    embedding: EmbeddingSettings = Field(default_factory=EmbeddingSettings)
    rerank: RerankSettings = Field(default_factory=RerankSettings)


class QdrantSettings(BaseModel):
    """The Qdrant server connection."""

    url: str = "http://localhost:6333"
    api_key: str | None = None
    timeout_seconds: float = 30.0
    check_compatibility: bool = True
    # Applies when a collection is created: keeps dense vectors on disk instead of in RAM.
    on_disk_vectors: bool = False


class LangfuseSettings(BaseModel):
    """Langfuse credentials; tracing is on when both keys are set."""

    public_key: str | None = None
    secret_key: str | None = None
    host: str = "https://cloud.langfuse.com"

    @property
    def enabled(self) -> bool:
        """Whether both the public and secret key are set."""
        return bool(self.public_key and self.secret_key)


class BudgetLimits(BaseModel):
    """Per-turn limits on search rounds, LLM calls, tokens, evidence and time."""

    model_config = ConfigDict(frozen=True)

    max_search_rounds: int = 3
    max_llm_calls: int = 10
    max_tokens: int = 40_000
    max_evidence_chars: int = 60_000
    deadline_seconds: float = 90.0


class GuardSettings(BaseModel):
    """Probability thresholds that turn guard answers into a verdict.

    Starting points from the vendor's guardrail cookbook (0.35 review, 0.70 block).
    """

    model_config = ConfigDict(frozen=True)

    block: float = 0.70
    review: float = 0.35
    scope: float = 0.5
    asks: float = 0.5


class AgentSettings(BaseModel):
    """The per-turn budget and the guard thresholds of the agent."""

    budget: BudgetLimits = Field(default_factory=BudgetLimits)
    guard: GuardSettings = Field(default_factory=GuardSettings)


class LabSettings(BaseSettings):
    """Every setting the lab reads, from `LAB_*` environment variables and the root `.env`.

    Nested fields use `__`, e.g. LAB_LLM__DEFAULT__MODEL. Priority is init arguments >
    environment > root `.env` > defaults. `PHARMA_*` variables are not read.
    """

    model_config = SettingsConfigDict(
        env_prefix="LAB_",
        env_nested_delimiter="__",
        env_file=repo_env_file() or ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm: LlmSettings = Field(default_factory=LlmSettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    qdrant: QdrantSettings = Field(default_factory=QdrantSettings)
    agent: AgentSettings = Field(default_factory=AgentSettings)
    langfuse: LangfuseSettings = Field(default_factory=LangfuseSettings)
