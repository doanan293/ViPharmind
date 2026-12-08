import json
from pathlib import Path

import pytest

import export_openapi
from pharma_agent.api.app import create_app
from pharma_agent.api.openapi import openapi_export_settings, render_openapi


def test_export_openapi_is_deterministic_and_matches_the_app(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    nested, flat = tmp_path / "frontend" / "openapi.json", tmp_path / "openapi.json"
    for output in (nested, flat):
        assert export_openapi.main(["--output", str(output)]) == 0
        assert f"wrote {output}" in capsys.readouterr().out

    text = nested.read_text(encoding="utf-8")
    assert nested.read_bytes() == flat.read_bytes()
    assert text == render_openapi(create_app(openapi_export_settings()))
    assert text.endswith("\n")
    document = json.loads(text)
    assert list(document) == sorted(document)
    authorize = document["paths"]["/api/v1/auth/google/authorize"]["get"]
    assert authorize["operationId"] == "oauth:google.cookie.authorize"
