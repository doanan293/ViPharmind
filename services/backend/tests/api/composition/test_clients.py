import json
from contextlib import AsyncExitStack
from typing import Any

import httpx
import pytest
import respx
from pydantic import SecretStr

from pharma_agent.api.composition.clients import open_email_sender, open_reranker
from pharma_agent.infra.notifications.email import LogEmailSender, ResendEmailSender
from pharma_agent.infra.retrieval.llama_cpp_reranker import (
    NativeReranker,
    NoopReranker,
)
from pharma_agent.shared.settings import EmailSettings, RerankSettings, Settings
from tests.domain.factories import chunk_uuid, make_hit

BASE = "http://rerank"


def settings_with(rerank: RerankSettings) -> Settings:
    return Settings(_env_file=None, retrieval={"rerank": rerank.model_dump()})


async def test_the_reranker_follows_the_protocol() -> None:
    async with AsyncExitStack() as stack:
        none = open_reranker(settings_with(RerankSettings(protocol="none")), stack)
        native = open_reranker(
            settings_with(RerankSettings(protocol="native_rerank")), stack
        )
    assert isinstance(none, NoopReranker)
    assert isinstance(native, NativeReranker)


@respx.mock(base_url=BASE)
async def test_the_reranker_sends_the_api_key_only_when_configured(
    respx_mock: respx.MockRouter,
) -> None:
    route = respx_mock.post("/v1/rerank").mock(
        return_value=httpx.Response(
            200, json={"results": [{"index": 0, "relevance_score": 0.5}]}
        )
    )
    for api_key in ("rerank-secret", None):
        async with AsyncExitStack() as stack:
            reranker = open_reranker(
                settings_with(
                    RerankSettings(
                        protocol="native_rerank", base_url=BASE, api_key=api_key
                    )
                ),
                stack,
            )
            await reranker.rerank("Q", [make_hit("a")], top_n=1)
    assert route.calls[0].request.headers["Authorization"] == "Bearer rerank-secret"
    assert "Authorization" not in route.calls[1].request.headers


@respx.mock
async def test_openrouter_is_served_by_the_native_reranker(
    respx_mock: respx.MockRouter,
) -> None:
    # OpenRouter's /api/v1/rerank takes the same body and answers with the same results.
    route = respx_mock.post("https://openrouter.ai/api/v1/rerank").mock(
        return_value=httpx.Response(
            200,
            json={
                "results": [
                    {"index": 1, "relevance_score": 0.9},
                    {"index": 0, "relevance_score": 0.2},
                ]
            },
        )
    )
    async with AsyncExitStack() as stack:
        reranker = open_reranker(
            settings_with(
                RerankSettings(
                    base_url="https://openrouter.ai/api",
                    api_key="sk-or-test",
                    model="qwen/qwen3-reranker-4b",
                )
            ),
            stack,
        )
        hits = await reranker.rerank("Q", [make_hit("a"), make_hit("b")], top_n=2)

    assert [h.chunk_version_id for h in hits] == [chunk_uuid("b"), chunk_uuid("a")]
    request = route.calls[0].request
    assert request.headers["Authorization"] == "Bearer sk-or-test"
    assert json.loads(request.content)["model"] == "qwen/qwen3-reranker-4b"


async def test_the_email_sender_follows_the_provider() -> None:
    async with AsyncExitStack() as stack:
        assert isinstance(open_email_sender(EmailSettings(), stack), LogEmailSender)
        resend = EmailSettings(provider="resend", resend_api_key=SecretStr("k"))
        assert isinstance(open_email_sender(resend, stack), ResendEmailSender)
        with pytest.raises(ValueError, match="RESEND_API_KEY"):
            open_email_sender(EmailSettings(provider="resend"), stack)


@respx.mock
async def test_one_resend_client_serves_every_email_and_closes_with_the_stack(
    respx_mock: respx.MockRouter,
) -> None:
    respx_mock.post("https://api.resend.com/emails").mock(
        return_value=httpx.Response(200, json={"id": "1"})
    )
    built: list[httpx.AsyncClient] = []

    class CountingClient(httpx.AsyncClient):
        def __init__(self, **kwargs: Any) -> None:
            super().__init__(**kwargs)
            built.append(self)

    resend = EmailSettings(provider="resend", resend_api_key=SecretStr("k"))
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(httpx, "AsyncClient", CountingClient)
        async with AsyncExitStack() as stack:
            sender = open_email_sender(resend, stack)
            for _ in range(2):
                await sender.send(to="a@b.c", subject="s", text="t", html="h")
    assert len(built) == 1 and built[0].is_closed
