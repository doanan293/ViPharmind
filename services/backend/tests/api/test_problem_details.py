"""Every error path answers with an RFC 9457 problem document (spec A §7)."""

import importlib
import pkgutil
from typing import Any

import httpx
import pytest
from fastapi import HTTPException, Request
from fastapi_users.router.common import ErrorCode

from pharma_agent.api.errors import STATUS_BY_ERROR, application_error_handler
from pharma_agent.application.account.errors import (
    CurrentPasswordInvalid,
    InvalidCode,
    InvalidCredentials,
)
from pharma_agent.application.corpus.errors import DocumentKeyTaken, QuotaExceeded
from pharma_agent.application.errors import ApplicationError
from tests.api.harness import build_harness

PROBLEM_MEDIA_TYPE = "application/problem+json"


def assert_problem(response: httpx.Response, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == PROBLEM_MEDIA_TYPE
    body = response.json()
    assert body["status"] == status
    assert body["code"] == code
    assert body["type"] == "urn:pharma-agent:problem:" + code.lower().replace("_", "-")
    assert body["title"] == code.replace("_", " ").capitalize()
    return body


async def test_application_error_is_a_problem() -> None:
    harness = build_harness()
    async with harness.client() as client:
        response = await client.get(f"/api/v1/conversations/{'f' * 32}")
    body = assert_problem(response, 404, "CONVERSATION_NOT_FOUND")
    assert body["type"] == "urn:pharma-agent:problem:conversation-not-found"
    assert body["title"] == "Conversation not found"
    assert body["detail"] == "f" * 32
    assert "errors" not in body


async def test_request_validation_error_lists_each_field() -> None:
    harness = build_harness()
    async with harness.client() as client:
        empty = await client.post("/api/v1/chat", json={"message": ""})
        bad_path = await client.get("/api/v1/conversations/nope")

    body = assert_problem(empty, 422, "VALIDATION_ERROR")
    assert "detail" not in body
    assert body["errors"] == [
        {
            "loc": ["body", "message"],
            "message": "String should have at least 1 character",
            "type": "string_too_short",
        }
    ]
    path_errors = assert_problem(bad_path, 422, "VALIDATION_ERROR")["errors"]
    assert [(item["loc"], item["type"]) for item in path_errors] == [
        (["path", "conversation_id"], "string_pattern_mismatch")
    ]


async def test_starlette_routing_errors_are_problems() -> None:
    harness = build_harness()
    async with harness.client() as client:
        missing = await client.get("/api/v1/nope")
        wrong_method = await client.delete("/api/v1/chat")

    assert "detail" not in assert_problem(missing, 404, "NOT_FOUND")
    assert_problem(wrong_method, 405, "METHOD_NOT_ALLOWED")
    assert wrong_method.headers["allow"] == "POST"


@pytest.mark.parametrize(
    ("status", "detail", "headers", "code", "expected_detail"),
    [
        (
            400,
            ErrorCode.REGISTER_USER_ALREADY_EXISTS,
            None,
            "REGISTER_USER_ALREADY_EXISTS",
            None,
        ),
        (
            400,
            {
                "code": ErrorCode.REGISTER_INVALID_PASSWORD,
                "reason": "Password is too short",
            },
            None,
            "REGISTER_INVALID_PASSWORD",
            "Password is too short",
        ),
        (400, ErrorCode.LOGIN_BAD_CREDENTIALS, None, "LOGIN_BAD_CREDENTIALS", None),
        (400, ErrorCode.OAUTH_INVALID_STATE, None, "OAUTH_INVALID_STATE", None),
        (401, None, {"WWW-Authenticate": "Bearer"}, "UNAUTHORIZED", None),
        (403, "not allowed here", None, "FORBIDDEN", "not allowed here"),
    ],
)
async def test_http_exceptions_keep_their_codes(
    status: int,
    detail: object,
    headers: dict[str, str] | None,
    code: str,
    expected_detail: str | None,
) -> None:
    harness = build_harness()

    async def fail() -> None:
        raise HTTPException(status_code=status, detail=detail, headers=headers)

    harness.app.add_api_route("/test/fail", fail, methods=["GET"])
    async with harness.client() as client:
        response = await client.get("/test/fail")

    body = assert_problem(response, status, code)
    assert body.get("detail") == expected_detail
    if headers is not None:
        assert response.headers["www-authenticate"] == "Bearer"


async def test_service_errors_have_stable_codes() -> None:
    starting = build_harness()
    transport = httpx.ASGITransport(app=starting.app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        # The lifespan has not run, so the container does not exist yet.
        assert_problem(await client.get("/api/v1/health"), 503, "SERVICE_STARTING")

    harness = build_harness(agent=False)
    async with harness.client() as client:
        chat = await client.post("/api/v1/chat", json={"message": "hi"})
        # The harness builds no account service, so account flows are off.
        forgot = await client.post(
            "/api/v1/auth/password/forgot", json={"email": "an@example.com"}
        )
    assert_problem(chat, 503, "AGENT_UNAVAILABLE")
    assert_problem(forgot, 503, "SERVICE_NOT_CONFIGURED")


async def test_unhandled_error_is_an_internal_error_problem() -> None:
    harness = build_harness()

    async def explode() -> None:
        raise RuntimeError("secret connection string")

    harness.app.add_api_route("/test/explode", explode, methods=["GET"])
    # Starlette re-raises after the 500 handler so the server logs the traceback;
    # the transport must not turn that into a test failure.
    transport = httpx.ASGITransport(app=harness.app, raise_app_exceptions=False)
    async with (
        harness.app.router.lifespan_context(harness.app),
        httpx.AsyncClient(transport=transport, base_url="http://testserver") as client,
    ):
        response = await client.get("/test/explode")

    body = assert_problem(response, 500, "INTERNAL_ERROR")
    assert "detail" not in body


async def test_a_taken_document_key_is_a_409_conflict() -> None:
    response = await application_error_handler(
        Request({"type": "http"}), DocumentKeyTaken("paracetamol")
    )
    assert response.status_code == 409
    assert b'"code":"DOCUMENT_KEY_CONFLICT"' in response.body


class UnmappedError(ApplicationError):
    code = "SOMETHING_NEW"


@pytest.mark.parametrize(
    ("error", "status", "code"),
    [
        (InvalidCode(), 422, "OTP_INVALID"),
        (InvalidCredentials(), 422, "LOGIN_BAD_CREDENTIALS"),
        (CurrentPasswordInvalid(), 422, "CURRENT_PASSWORD_INVALID"),
        (QuotaExceeded(unit="collections", used=5, limit=5), 409, "QUOTA_EXCEEDED"),
        (UnmappedError("internal detail"), 500, "SOMETHING_NEW"),
    ],
)
async def test_application_errors_map_to_their_status(
    error: ApplicationError, status: int, code: str
) -> None:
    response = await application_error_handler(Request({"type": "http"}), error)
    assert response.status_code == status
    assert f'"code":"{code}"'.encode() in bytes(response.body)


def application_error_classes() -> set[type[ApplicationError]]:
    package = importlib.import_module("pharma_agent.application")
    for module in pkgutil.walk_packages(package.__path__, "pharma_agent.application."):
        importlib.import_module(module.name)
    found: set[type[ApplicationError]] = set()
    pending = list(ApplicationError.__subclasses__())
    while pending:
        kind = pending.pop()
        if kind.__module__.startswith("pharma_agent.") and kind not in found:
            found.add(kind)
            pending.extend(kind.__subclasses__())
    return found


def test_every_application_error_has_a_status() -> None:
    unmapped = sorted(
        kind.__name__
        for kind in application_error_classes()
        if not any(issubclass(kind, mapped) for mapped in STATUS_BY_ERROR)
    )
    assert unmapped == []
