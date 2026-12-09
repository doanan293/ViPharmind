import logging
import os
from pathlib import Path
from typing import Any, Literal, override

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

from pharma_agent.shared.budget import BudgetLimits
from pharma_agent.shared.roles import LlmRole

# Shortest accepted signing or shared secret, in characters.
MIN_SECRET_LENGTH = 32

# The reasoning levels an OpenAI-compatible chat server accepts; `None` leaves it unset.
ReasoningEffort = (
    Literal["none", "minimal", "low", "medium", "high", "xhigh", "max"] | None
)

logger = logging.getLogger(__name__)

# Role names of removed steps (the ReAct `agent`): a deployment may still set them.
REMOVED_ROLES = frozenset({"agent"})
# Model ids of the removed SystemOne decision models (Jev); chat completions cannot call them.
DECISION_MODEL_PREFIX = "~typesafe/"

SETTINGS_FILE_VARIABLE = "PHARMA_SETTINGS_FILE"
ENV_PREFIX = "PHARMA_"
ENV_NESTED_DELIMITER = "__"
_PACKAGE_DIR = Path(__file__).resolve().parent.parent


def settings_yaml_path() -> Path:
    """The YAML with the values shared by every deployment.

    `PHARMA_SETTINGS_FILE` replaces it (a path that is not a file is an error, so a typo
    cannot fall back to the code defaults); otherwise it is `settings.yaml` inside the package,
    so it is found wherever the process starts.
    """
    override = os.environ.get(SETTINGS_FILE_VARIABLE)
    if not override:
        return _PACKAGE_DIR / "settings.yaml"
    path = Path(override)
    if not path.is_file():
        raise FileNotFoundError(f"{SETTINGS_FILE_VARIABLE} is not a file: {override}")
    return path


def repo_env_file() -> Path | None:
    """The repository's root `.env` path, found by walking up to the directory with `uv.lock`.

    None when the package is not inside the repository (the Docker image gets its
    environment from the container instead).
    """
    for directory in _PACKAGE_DIR.parents:
        if (directory / "uv.lock").is_file():
            return directory / ".env"
    return None


class LlmEndpoint(BaseModel):
    """One LLM endpoint as configured; unset fields fall back to the default."""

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

    @field_validator("roles", mode="before")
    @classmethod
    def _drop_removed_roles(cls, roles: Any) -> Any:
        """Ignore the roles in `REMOVED_ROLES`; any other unknown role is still an error.

        A deployment may still set `PHARMA_LLM__ROLES__AGENT__*`; it must not stop startup,
        while a typo of a live role must.
        """
        if not isinstance(roles, dict):
            return roles
        return {
            key: value
            for key, value in roles.items()
            if str(key).lower() not in REMOVED_ROLES
        }

    @model_validator(mode="after")
    def _warn_about_decision_models(self) -> "LlmSettings":
        """Log a warning for a role still set to a removed SystemOne decision model."""
        endpoints = {"default": self.default} | {
            role.value: endpoint for role, endpoint in self.roles.items()
        }
        for name, endpoint in endpoints.items():
            if endpoint.model and endpoint.model.startswith(DECISION_MODEL_PREFIX):
                logger.warning(
                    "LLM %s uses the removed decision model %s, which chat completions "
                    "cannot call; set a chat model instead",
                    name,
                    endpoint.model,
                )
        return self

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
                f"no api_key for LLM role {role.value}: set PHARMA_LLM__DEFAULT__API_KEY"
            )
        model = override.model or self.default.model
        if not model:
            raise ValueError(
                f"no model for LLM role {role.value}: set PHARMA_LLM__DEFAULT__MODEL "
                f"or PHARMA_LLM__ROLES__{role.name}__MODEL"
            )
        return ResolvedEndpoint(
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
    # A single query (candidate_k=20) is scored in full.
    max_candidates: int = Field(default=40, ge=1)
    timeout_seconds: float = 120.0
    # Concurrent /v1/rerank requests; each carries a whole search round (compose sets 1).
    max_concurrent: int = Field(default=2, ge=1)


class RetrievalSettings(BaseModel):
    """Hybrid search over Qdrant and the corpus: fusion and candidate counts."""

    # Alias of the physical collection chunks_<embedding model slug> (spec C §8.3).
    qdrant_collection: str = "chunks_current"
    # Scope of runs without a user (CLI ask/check); each needs a current release. Chat
    # over the API searches what the signed-in user may see.
    collections: list[str] = Field(default_factory=lambda: ["formulary"])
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
    # Applies when a collection is created: keeps dense vectors on disk instead of in RAM
    # (Qdrant Cloud's free tier has 1 GB of RAM).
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


class PostgresSettings(BaseModel):
    """The Postgres connection (SQLAlchemy DSN) and pool."""

    dsn: str = "postgresql+psycopg://vipharmind:vipharmind@localhost:5433/vipharmind"
    pool_size: int = 10
    echo: bool = False

    @property
    def conninfo(self) -> str:
        """The libpq connection string for raw psycopg connections."""
        return self.dsn.replace("postgresql+psycopg://", "postgresql://", 1)


# Argon2 hashes or checks running at once unless configured otherwise.
MAX_CONCURRENT_HASHES = 4


class AuthSettings(BaseModel):
    """Sessions, secrets, Google sign-in and account rate limits.

    The JWT, CSRF and OTP secrets must be at least 32 characters when set.
    """

    jwt_secret: SecretStr | None = None
    session_lifetime_seconds: int = Field(default=7 * 24 * 3600, ge=60)
    # Browsers accept Secure cookies on http://localhost, so this stays on in development.
    cookie_secure: bool = True
    csrf_secret: SecretStr | None = None
    otp_secret: SecretStr | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    frontend_url: str = "http://localhost:3000"
    # One-time codes sent from one client address per hour. A local demo sends every
    # account's codes from the machine running it, so devops/compose/compose.demo.yaml raises it.
    code_sends_per_ip_per_hour: int = Field(default=20, ge=1)
    # Failed sign-ins per account and per client address in the login window (15 minutes).
    login_failures_per_window: int = Field(default=10, ge=1)
    # Argon2 hashes or checks running at once. Each takes about 64 MiB and a worker thread,
    # so a burst of sign-ins must queue instead of exhausting memory and the thread pool.
    max_concurrent_hashes: int = Field(default=MAX_CONCURRENT_HASHES, ge=1)

    @field_validator("jwt_secret", "csrf_secret", "otp_secret")
    @classmethod
    def _secret_length(
        cls, value: SecretStr | None, info: ValidationInfo
    ) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_SECRET_LENGTH:
            raise ValueError(
                f"{info.field_name} must be at least {MIN_SECRET_LENGTH} characters"
            )
        return value

    @property
    def google_enabled(self) -> bool:
        """Whether the Google client id and secret are both set."""
        return bool(self.google_client_id and self.google_client_secret)

    def require_jwt_secret(self) -> str:
        """The JWT secret.

        Raises:
            ValueError: When PHARMA_AUTH__JWT_SECRET is not set.
        """
        if self.jwt_secret is None:
            raise ValueError("set PHARMA_AUTH__JWT_SECRET (at least 32 characters)")
        return self.jwt_secret.get_secret_value()

    def require_otp_secret(self) -> str:
        """The one-time code secret.

        Raises:
            ValueError: When PHARMA_AUTH__OTP_SECRET is not set.
        """
        if self.otp_secret is None:
            raise ValueError("set PHARMA_AUTH__OTP_SECRET (at least 32 characters)")
        return self.otp_secret.get_secret_value()

    def require_csrf_secret(self) -> str:
        """The CSRF secret.

        Raises:
            ValueError: When PHARMA_AUTH__CSRF_SECRET is not set.
        """
        if self.csrf_secret is None:
            raise ValueError("set PHARMA_AUTH__CSRF_SECRET (at least 32 characters)")
        return self.csrf_secret.get_secret_value()


class ApiSettings(BaseModel):
    """Where the API listens, CORS, and which proxies are trusted for client IPs."""

    host: str = "127.0.0.1"
    port: int = 8000
    # The browser reaches the API on the same origin (nginx or the dev proxy): no CORS by default.
    cors_origins: list[str] = Field(default_factory=list)
    # Reverse proxies in front of the API that append to X-Forwarded-For (0 trusts none, so
    # per-IP limits use the TCP peer). On Vercel set 1.
    trusted_proxy_hops: int = Field(default=0, ge=0)
    # Shared with the frontend's /api proxy (API_PROXY_SECRET there): requests carrying it
    # in X-Vipharmind-Proxy count that proxy as one more trusted hop.
    proxy_secret: SecretStr | None = None


class MemorySettings(BaseModel):
    """How much conversation history a turn sees and when it is summarized."""

    context_turns: int = 4
    context_chars: int = 4000
    summary_every_turns: int = 2
    summary_max_chars: int = 1500


class CorpusSettings(BaseModel):
    """Corpus import and release commands (spec C §8.2, §8.5)."""

    embed_batch_size: int = Field(default=32, ge=1)
    embed_max_concurrent: int = Field(default=1, ge=1)
    gc_keep: int = Field(default=2, ge=0)


class JobsSettings(BaseModel):
    """How publish jobs run (spec §5.3).

    `inprocess` runs them in the API process after the request returns (local, tests);
    `inline` runs them inside the publish request (Vercel Functions, which may freeze once
    they have answered).
    """

    dispatcher: Literal["inprocess", "inline"] = "inprocess"
    max_attempts: int = Field(default=3, ge=1)
    # An open job older than this has no runner left, so the next publish takes over. It
    # must outlast any runner: Vercel stops an inline publish request after its maxDuration
    # (300 s in services/backend/vercel.json). Raise it when `inprocess` embeds on slow hardware.
    stale_after_seconds: int = Field(default=330, ge=60)


class QuotaSettings(BaseModel):
    """Default quotas of spec §2; users and organizations may override them in the DB."""

    document_chars: int = Field(default=200_000, ge=1)
    documents_per_collection: int = Field(default=100, ge=1)
    user_text_bytes: int = Field(default=1_000_000, ge=0)
    user_collections: int = Field(default=5, ge=0)
    org_text_bytes: int = Field(default=5_000_000, ge=0)
    org_collections: int = Field(default=20, ge=0)


class EmailSettings(BaseModel):
    """Where account emails go. `log` writes them to the log: local runs and tests only."""

    provider: Literal["log", "resend"] = "log"
    sender: str = "ViPharmind <no-reply@vipharmind.local>"
    resend_api_key: SecretStr | None = None
    timeout_seconds: float = Field(default=10.0, gt=0)


class SmsSettings(BaseModel):
    """`log` writes SMS to the log; `none` turns phone sign-in off (spec §2).

    A real provider is plugged in later; until then production runs with `none`.
    """

    provider: Literal["log", "none"] = "log"
    # ISO 3166 regions SMS may go to; anything else is rejected before sending.
    allowed_country_codes: list[str] = Field(default_factory=lambda: ["VN"])


class Settings(BaseSettings):
    """Every setting, read from `PHARMA_*` environment variables and `.env`.

    Nested fields use `__`, e.g. PHARMA_LLM__DEFAULT__MODEL; only CRON_SECRET has no
    prefix. Values shared by every deployment come from `settings.yaml`; priority is init
    arguments > environment > root `.env` > `settings.yaml` > defaults.
    """

    model_config = SettingsConfigDict(
        env_prefix=ENV_PREFIX,
        env_nested_delimiter=ENV_NESTED_DELIMITER,
        env_file=repo_env_file() or ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    llm: LlmSettings = Field(default_factory=LlmSettings)
    retrieval: RetrievalSettings = Field(default_factory=RetrievalSettings)
    qdrant: QdrantSettings = Field(default_factory=QdrantSettings)
    budget: BudgetLimits = Field(default_factory=BudgetLimits)
    langfuse: LangfuseSettings = Field(default_factory=LangfuseSettings)
    postgres: PostgresSettings = Field(default_factory=PostgresSettings)
    auth: AuthSettings = Field(default_factory=AuthSettings)
    email: EmailSettings = Field(default_factory=EmailSettings)
    sms: SmsSettings = Field(default_factory=SmsSettings)
    api: ApiSettings = Field(default_factory=ApiSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    corpus: CorpusSettings = Field(default_factory=CorpusSettings)
    quotas: QuotaSettings = Field(default_factory=QuotaSettings)
    jobs: JobsSettings = Field(default_factory=JobsSettings)
    # Vercel Cron sends `Authorization: Bearer <CRON_SECRET>` only from a variable with
    # exactly that name, so this one has no PHARMA_ prefix. Unset, maintenance is refused.
    cron_secret: SecretStr | None = Field(default=None, validation_alias="CRON_SECRET")

    @classmethod
    @override
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Add `settings.yaml` below the environment and `.env`."""
        yaml_settings = YamlConfigSettingsSource(
            settings_cls, yaml_file=settings_yaml_path(), yaml_file_encoding="utf-8"
        )
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            yaml_settings,
            file_secret_settings,
        )

    @field_validator("cron_secret")
    @classmethod
    def _cron_secret_length(cls, value: SecretStr | None) -> SecretStr | None:
        if value is not None and len(value.get_secret_value()) < MIN_SECRET_LENGTH:
            raise ValueError(
                f"CRON_SECRET must be at least {MIN_SECRET_LENGTH} characters"
            )
        return value


def _model_field_path(model: type[BaseModel], parts: list[str]) -> str | None:
    """The dotted path of `parts` when they name a field, descending into models."""
    field = model.model_fields.get(parts[0])
    if field is None:
        return None
    if len(parts) == 1:
        return parts[0]
    annotation = field.annotation
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        rest = _model_field_path(annotation, parts[1:])
        return None if rest is None else f"{parts[0]}.{rest}"
    return None


def _role_field_path(parts: list[str]) -> str | None:
    """The path of `llm.roles.<role>[.<field>]`, None for an unknown role or field."""
    role, *fields = parts[2:]
    if role not in {known.value for known in LlmRole}:
        return None
    if fields and (fields[1:] or fields[0] not in LlmEndpoint.model_fields):
        return None
    return ".".join(parts)


def environment_field_path(name: str) -> str | None:
    """The dotted settings field the `PHARMA_*` variable `name` sets.

    None when it sets no field, such as a setting that was removed: `Settings` ignores
    such a variable, and devops/vercel/sync_env.py lists it for deletion.
    """
    if not name.startswith(ENV_PREFIX):
        return None
    parts = name.removeprefix(ENV_PREFIX).lower().split(ENV_NESTED_DELIMITER)
    if parts[:2] == ["llm", "roles"] and parts[2:]:
        return _role_field_path(parts)
    return _model_field_path(Settings, parts)
