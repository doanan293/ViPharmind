from pathlib import Path

from pharma_lab.common.config.environment import load_project_env


def test_load_project_env_leaves_settings_to_the_env_file(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(
        "KAGGLE_API_TOKEN=k\nPHARMA_LLM__DEFAULT__MODEL=dev-model\n"
        "LAB_LLM__DEFAULT__MODEL=lab-model\nCRON_SECRET=c\n"
    )
    environ: dict[str, str] = {}

    load_project_env(env_file, environ)

    # A LAB_* process variable would override the file a command names with --env-file.
    assert environ == {"KAGGLE_API_TOKEN": "k"}
