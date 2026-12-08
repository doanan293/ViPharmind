from pathlib import Path

from pharma_lab.config.environment import load_project_env


def test_load_project_env_leaves_backend_settings_to_the_backend_env_file(
    tmp_path: Path,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "KAGGLE_API_TOKEN=k\nPHARMA_LLM__DEFAULT__MODEL=dev-model\nCRON_SECRET=c\n"
    )
    environ: dict[str, str] = {}

    load_project_env(env_file, environ)

    assert environ == {"KAGGLE_API_TOKEN": "k"}
