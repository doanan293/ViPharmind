from pathlib import Path

import pytest

from _env import build_parser


def test_env_file_must_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    parser = build_parser("test")

    with pytest.raises(SystemExit) as stopped:
        parser.parse_args(["--env-file", str(tmp_path / ".env.prod")])

    assert stopped.value.code == 2
    assert "not a file" in capsys.readouterr().err


def test_env_file_is_read_as_a_path(tmp_path: Path) -> None:
    env_file = tmp_path / ".env.prod"
    env_file.write_text("")

    assert (
        build_parser("test").parse_args(["--env-file", str(env_file)]).env_file
        == env_file
    )
