import asyncio
import time

import pytest

from tests.api.harness import build_harness


async def _down() -> bool:
    return False


async def _up() -> bool:
    return True


async def test_health_ok_and_degraded() -> None:
    ok = build_harness(authenticated=False, health={"postgres": _up})
    async with ok.client() as client:
        response = await client.get("/api/v1/health")
        assert response.status_code == 200
        assert response.json() == {
            "status": "ok",
            "agent": True,
            "checks": {"postgres": True},
            "reasons": {},
            "phone_sign_in_enabled": True,
            "google_sign_in_enabled": False,
        }

    degraded = build_harness(
        authenticated=False,
        agent=False,
        health={"postgres": _up, "corpus": _down},
        health_reasons={"corpus": "CORPUS_NOT_READY"},
    )
    async with degraded.client() as client:
        response = await client.get("/api/v1/health")
        assert response.status_code == 503
        assert response.json() == {
            "status": "degraded",
            "agent": False,
            "checks": {"postgres": True, "corpus": False},
            "reasons": {"corpus": "CORPUS_NOT_READY"},
            "phone_sign_in_enabled": True,
            "google_sign_in_enabled": False,
        }


async def test_reasons_list_only_failed_checks() -> None:
    harness = build_harness(
        authenticated=False,
        health={"postgres": _down, "corpus": _up},
        health_reasons={"corpus": "CORPUS_NOT_READY"},
    )
    async with harness.client() as client:
        response = await client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["reasons"] == {}


async def test_health_tells_the_sign_in_page_when_sms_is_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHARMA_SMS__PROVIDER", "none")
    harness = build_harness(authenticated=False, health={"postgres": _up})
    async with harness.client() as client:
        body = (await client.get("/api/v1/health")).json()
    assert body["phone_sign_in_enabled"] is False


async def test_health_tells_the_sign_in_page_when_google_is_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PHARMA_AUTH__GOOGLE_CLIENT_ID", "client-id")
    monkeypatch.setenv("PHARMA_AUTH__GOOGLE_CLIENT_SECRET", "client-secret")
    harness = build_harness(authenticated=False, health={"postgres": _up})
    async with harness.client() as client:
        body = (await client.get("/api/v1/health")).json()
    assert body["google_sign_in_enabled"] is True


async def test_a_hanging_check_fails_within_three_seconds() -> None:
    async def hangs() -> bool:
        await asyncio.Event().wait()
        return True

    harness = build_harness(
        authenticated=False,
        health={"postgres": _up, "corpus": hangs},
        health_reasons={"corpus": "CORPUS_NOT_READY"},
    )
    async with harness.client() as client:
        started = time.monotonic()
        response = await asyncio.wait_for(client.get("/api/v1/health"), timeout=10)
        elapsed = time.monotonic() - started
    assert elapsed < 3
    assert response.status_code == 503
    assert response.json()["checks"] == {"postgres": True, "corpus": False}


async def test_a_second_call_within_five_seconds_reuses_the_result() -> None:
    calls: list[str] = []

    async def counted() -> bool:
        calls.append("postgres")
        return True

    harness = build_harness(authenticated=False, health={"postgres": counted})
    async with harness.client() as client:
        first = await client.get("/api/v1/health")
        second = await client.get("/api/v1/health")
    assert first.json() == second.json()
    assert calls == ["postgres"]


async def test_a_check_that_raises_counts_as_down() -> None:
    async def broken() -> bool:
        raise ConnectionError("refused")

    harness = build_harness(authenticated=False, health={"postgres": broken})
    async with harness.client() as client:
        response = await client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["checks"] == {"postgres": False}
