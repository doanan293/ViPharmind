import pytest

from pharma_agent.main import main

HOST = "127.0.0.1"


def test_main_serves_the_api_factory_with_the_settings_port(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, object] = {}

    def run(app: str, **kwargs: object) -> None:
        calls.update(app=app, **kwargs)

    monkeypatch.setattr("uvicorn.run", run)
    monkeypatch.setenv("PHARMA_API__PORT", "9001")
    main(["--host", HOST])
    assert calls["app"] == "pharma_agent.api.app:create_app"
    assert calls["factory"] is True
    assert (calls["host"], calls["port"], calls["reload"]) == (HOST, 9001, False)


def test_main_reload_flag_turns_on_autoreload(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: dict[str, object] = {}

    def run(app: str, **kwargs: object) -> None:
        calls.update(app=app, **kwargs)

    monkeypatch.setattr("uvicorn.run", run)
    main(["--reload"])
    assert calls["reload"] is True
