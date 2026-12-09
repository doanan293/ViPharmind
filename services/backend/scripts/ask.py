"""Run one question end to end: `scripts/ask.py "Paracetamol uống bao nhiêu?"`."""

import asyncio
import json
import sys
from collections.abc import Sequence
from contextlib import AsyncExitStack
from typing import Any

from _env import build_parser, load_settings, say
from pharma_agent.api.composition.agent import Application, build_application
from pharma_agent.application.progress import EventType, ProgressEvent
from pharma_agent.domain.retrieval.models import page_label
from pharma_agent.shared.settings import Settings


async def _ask(settings: Settings, question: str, *, json_output: bool) -> None:
    async with AsyncExitStack() as stack:
        application = build_application(settings, stack)
        await _run_turn(application, question, json_output=json_output)


async def _run_turn(
    application: Application, question: str, *, json_output: bool
) -> None:
    execution = application.runner.start(user_id="cli", message=question)
    evidence: list[dict[str, Any]] = []
    async for event in execution.events():
        if json_output:
            if event.type is EventType.EVIDENCE:
                evidence = event.data["items"]
            continue
        _render(event, evidence)
    outcome = execution.outcome
    if outcome is None:
        msg = "the turn finished without an outcome"
        raise RuntimeError(msg)
    if json_output:
        say(
            json.dumps(
                {
                    "status": outcome.run.status.value,
                    "answer": outcome.answer_text,
                    "citations": [c.model_dump(mode="json") for c in outcome.citations],
                    "evidence": evidence,
                    "trace": outcome.run.to_trace(),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return
    say("")
    for citation in outcome.citations:
        label = page_label(citation.start_page, citation.end_page)
        pages = f" ({label})" if label else ""
        say(f"[{citation.index}] {citation.title} > {citation.section}{pages}")
    usage = outcome.run.usage
    say(
        f"status: {outcome.run.status.value} | llm calls: {usage.llm_calls} | tokens: {usage.total_tokens} | search rounds: {usage.search_rounds}"
    )


def _render(event: ProgressEvent, evidence: list[dict[str, Any]]) -> None:
    if event.type is EventType.PHASE:
        say(f"… {event.data['phase']}", err=True)
    elif event.type is EventType.EVIDENCE:
        evidence.extend(event.data["items"])
        say(f"… evidence: {len(event.data['items'])} nguồn", err=True)
    elif event.type is EventType.TOKEN:
        sys.stdout.write(event.data["text"])
        sys.stdout.flush()
    elif event.type is EventType.RESET:
        say("\n!! Câu trả lời bị gián đoạn.", err=True)
    elif event.type is EventType.DONE and event.data.get("persisted") is False:
        say("!! Không lưu được lượt hội thoại này.", err=True)


def main(argv: Sequence[str] | None = None) -> int:
    """Answer `question` with the configuration in `.env`."""
    parser = build_parser("Run one question-and-answer turn")
    parser.add_argument("question", help="A question about medicines")
    parser.add_argument(
        "--json", action="store_true", help="Print JSON instead of streaming"
    )
    args = parser.parse_args(argv)
    settings = load_settings(args.env_file)
    asyncio.run(_ask(settings, args.question, json_output=args.json))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
