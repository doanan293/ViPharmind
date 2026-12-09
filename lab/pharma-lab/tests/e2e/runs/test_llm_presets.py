import json

import pytest

from pharma_lab.e2e.runs.kaggle.kernel_env import kernel_lab_env
from pharma_lab.e2e.runs.llm_presets import PRESETS, preset_named
from pharma_lab.models.llm.models import LlmRole


def env_for(name: str) -> dict[str, str]:
    return kernel_lab_env(
        llm_port=11434,
        rerank_port=11435,
        embedding_port=11436,
        qdrant_url="http://127.0.0.1:6333",
        preset=PRESETS[name],
    )


def test_qwen_preset_env_is_byte_identical_to_current() -> None:
    default = kernel_lab_env(
        llm_port=11434,
        rerank_port=11435,
        embedding_port=11436,
        qdrant_url="http://127.0.0.1:6333",
    )

    assert env_for("qwen") == default
    assert default["LAB_LLM__ROLES__AGENT__MODEL"] == "qwen3.5:9b-q8_0"
    assert default["LAB_LLM__DEFAULT__API_KEY"] == "kernel"
    assert not [k for k in default if k.startswith("LAB_LLM__DEFAULT__EXTRA")]
    assert len(default) == 14 + 4 * len(LlmRole)


@pytest.mark.parametrize("name", sorted(PRESETS))
def test_every_llm_role_is_covered_by_every_preset(name: str) -> None:
    assert set(PRESETS[name].roles) == {role.name for role in LlmRole}
    values = env_for(name)
    for role in LlmRole:
        assert f"LAB_LLM__ROLES__{role.name}__MODEL" in values


def test_codex_preset_points_at_localhost_only() -> None:
    preset = PRESETS["codex"]
    values = env_for("codex")

    assert preset.needs_proxy
    assert preset.providers == frozenset({"codex"})
    urls = [v for k, v in values.items() if k.endswith("LLM__DEFAULT__BASE_URL")]
    urls += [
        v
        for k, v in values.items()
        if k.startswith("LAB_LLM__ROLES__") and k.endswith("BASE_URL")
    ]
    assert urls
    assert set(urls) == {"http://127.0.0.1:8317/v1"}
    assert values["LAB_LLM__DEFAULT__API_KEY"] == "proxypal-local"
    # Retrieval still runs on the kernel's own servers.
    assert values["LAB_RETRIEVAL__RERANK__BASE_URL"] == "http://127.0.0.1:11435"
    assert "enable_thinking" not in json.dumps(values)


def test_codex_uses_gpt_luna_for_every_role() -> None:
    values = env_for("codex")

    for role in LlmRole:
        assert values[f"LAB_LLM__ROLES__{role.name}__MODEL"] == "gpt-6-luna"


def test_codex_reasoning_is_off_like_the_open_model() -> None:
    values = env_for("codex")

    for role in LlmRole:
        assert values[f"LAB_LLM__ROLES__{role.name}__REASONING_EFFORT"] == "none"


def test_codex_model_comes_from_the_environment_then_the_job(monkeypatch) -> None:
    monkeypatch.setenv("LAB_CODEX_MODEL", "gpt-5.6-luna")

    assert preset_named("codex").roles["ANSWER"].model == "gpt-5.6-luna"
    assert preset_named("codex", "other").roles["ANSWER"].model == "other"
    assert preset_named("qwen").roles["ANSWER"].model == "qwen3.5:9b-q8_0"


def test_qwen_needs_no_proxy() -> None:
    assert not PRESETS["qwen"].needs_proxy
    assert PRESETS["qwen"].providers == frozenset()


def test_unknown_preset_lists_the_valid_names() -> None:
    with pytest.raises(ValueError, match=r"codex, qwen"):
        preset_named("gpt")


@pytest.mark.parametrize("name", ["gemini", "opus"])
def test_the_retired_presets_are_gone(name: str) -> None:
    assert name not in PRESETS
    with pytest.raises(ValueError, match="unknown LLM preset"):
        preset_named(name)


def test_only_the_subscription_preset_has_a_request_ceiling() -> None:
    assert PRESETS["qwen"].max_in_flight is None
    assert PRESETS["codex"].max_in_flight == 2
