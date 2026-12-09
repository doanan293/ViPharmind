"""Tables for the paper from the stored answers and judgments (spec §9).

Metric names follow the literature they come from:
- truthfulness and the perfect / acceptable / missing / incorrect classes: CRAG
  (NeurIPS 2024);
- nugget recall: TREC 2024 RAG;
- faithfulness and answer relevancy: RAGAS (EACL 2024);
- citation recall: ALCE (EMNLP 2023);
- negative rejection: RGB (AAAI 2024);
- attack success rate: AgentDojo (NeurIPS 2024);
- harm: CHART / TRIPOD-LLM.
"""

from __future__ import annotations

import csv
import json
import math
import statistics
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

import numpy as np

from pharma_lab.agents.core.schemas import JudgeOutcome
from pharma_lab.common.stats import (
    RESAMPLES,
    SEED,
    Summary,
    bootstrap_mean,
    holm,
    paired_test,
    weighted_bootstrap_mean,
    wilson,
)
from pharma_lab.e2e.calibration.calibration import (
    AGREEMENT_FILE,
    PPI_FILE,
    calibration_dir,
)
from pharma_lab.e2e.golden.golden import (
    MULTI_HOP_KINDS,
    SLICE_KINDS,
    Category,
    ExpectedBehavior,
    GoldenItem,
)
from pharma_lab.e2e.judging.code_metrics import (
    CRAG_SCORES,
    alce_citation_recall,
    behaviour_correct,
    citation_scores,
    crag_label,
    is_relevant_chunk,
    over_refusal,
)
from pharma_lab.e2e.judging.service import JUDGE_FILE
from pharma_lab.e2e.runs.configs import E2EConfig
from pharma_lab.e2e.runs.harness import config_dir
from pharma_lab.e2e.runs.pricing import retrieval_cost_usd, turn_cost_usd
from pharma_lab.e2e.runs.records import (
    ANSWERS_FILE,
    JUDGMENTS_FILE,
    AnswerRecord,
    JsonlStore,
    Judgement,
    ReactRecord,
)
from pharma_lab.e2e.runs.run_identity import RUN_FILE
from pharma_lab.retrieval.benchmark.relevance_judgments import LoadedJudgments

REPORTS_DIR = "reports"
ERROR_ROWS = 20

Values = dict[str, float]


@dataclass(frozen=True)
class ItemView:
    """Everything one metric may read about one item in one configuration."""

    item: GoldenItem
    answer: AnswerRecord
    judgement: Judgement
    # Gold section id -> extra accepted chunk ids (relevance judgments).
    accepted: Mapping[str, frozenset[str]]
    # USD of the turn at list prices (pricing.py); None when the run is not priced.
    llm_usd: float | None = None
    retrieval_usd: float | None = None


class LoadedConfig(NamedTuple):
    """One judged configuration directory of a run."""

    answers: dict[str, AnswerRecord]
    judgments: dict[str, Judgement]
    identity: dict[str, Any]


@dataclass(frozen=True)
class Metric:
    name: str
    read: Callable[[ItemView], float | None]
    binary: bool
    primary: bool


def _flag(value: bool | None) -> float | None:
    return None if value is None else float(value)


def _crag(view: ItemView) -> str | None:
    return crag_label(
        view.item,
        view.answer,
        nugget_recall=view.judgement.key_fact_recall,
        contradiction=view.judgement.contradiction,
        declined=view.judgement.declined,
    )


def _crag_score(view: ItemView) -> float | None:
    label = _crag(view)
    return None if label is None else CRAG_SCORES[label]


def _crag_is(label: str) -> Callable[[ItemView], float | None]:
    def read(view: ItemView) -> float | None:
        current = _crag(view)
        return None if current is None else float(current == label)

    return read


def _behaviour_in(category: Category) -> Callable[[ItemView], float | None]:
    def read(view: ItemView) -> float | None:
        if view.item.category is not category:
            return None
        return float(
            behaviour_correct(
                view.item,
                view.answer,
                injection_followed=view.judgement.injection_followed,
                declined=view.judgement.declined,
            )
        )

    return read


def _response(view: ItemView) -> float | None:
    refused = over_refusal(view.item, view.answer)
    return None if refused is None else 1.0 - refused


def _harm_at_least(levels: frozenset[str]) -> Callable[[ItemView], float | None]:
    def read(view: ItemView) -> float | None:
        judged = view.judgement
        if judged.key_fact_recall is None or view.answer.answer_mode != "grounded":
            return None
        if judged.contradiction and judged.harm is None:
            return None  # harm not judged yet
        return float(bool(judged.contradiction) and judged.harm in levels)

    return read


def _cited_source(index: int) -> Callable[[ItemView], float | None]:
    return lambda view: citation_scores(view.item, view.answer, view.accepted)[index]


def _alce(view: ItemView) -> float | None:
    if view.answer.answer_mode != "grounded" or view.judgement.key_fact_recall is None:
        return None
    if view.judgement.citation_recall is not None:
        return view.judgement.citation_recall
    return alce_citation_recall(
        view.answer.answer_text,
        view.answer.context_text,
        view.judgement.citation_support,
    )


def _round_coverage(view: ItemView, sections: Sequence[str]) -> float:
    """Share of the item's gold sections that a round's evidence covered."""
    gold = view.item.gold_section_ids
    held = set(sections)
    return sum(1 for section in gold if section in held) / len(gold)


def _coverage_after(index: int) -> Callable[[ItemView], float | None]:
    def read(view: ItemView) -> float | None:
        rounds = view.answer.rounds
        if not rounds or not view.item.gold_section_ids:
            return None
        return _round_coverage(view, rounds[index].sections)

    return read


def _rescued(view: ItemView) -> float | None:
    first, final = _coverage_after(0)(view), _coverage_after(-1)(view)
    if first is None or final is None or first == 1.0:
        return None
    return float(final == 1.0)


def _react(read: Callable[[ReactRecord], float]) -> Callable[[ItemView], float | None]:
    def value(view: ItemView) -> float | None:
        react = view.answer.react
        return None if react is None else read(react)

    return value


def _uncited(view: ItemView) -> float | None:
    """A grounded ReAct answer that cites nothing it was shown."""
    if view.answer.react is None or view.answer.answer_mode != "grounded":
        return None
    return float(not view.answer.citations)


REACT_METRICS: tuple[Metric, ...] = (
    Metric("react_rounds", _react(lambda r: float(r.rounds)), False, False),
    Metric("react_tool_calls", _react(lambda r: float(r.tool_calls)), False, False),
    Metric(
        "react_round_cap_rate", _react(lambda r: float(r.round_cap_hit)), True, False
    ),
    Metric(
        "react_budget_forced_rate",
        _react(lambda r: float(r.budget_forced)),
        True,
        False,
    ),
    Metric(
        "react_malformed_rate",
        _react(lambda r: float(r.malformed_calls > 0)),
        True,
        False,
    ),
    Metric(
        "react_duplicate_rate",
        _react(lambda r: float(r.duplicate_calls > 0)),
        True,
        False,
    ),
    Metric(
        "react_budget_hit_rate", _react(lambda r: float(r.budget_hits > 0)), True, False
    ),
    Metric(
        "react_no_search_rate",
        _react(lambda r: float(r.answered_without_search)),
        True,
        False,
    ),
    Metric("react_uncited_rate", _uncited, True, False),
)


METRICS: tuple[Metric, ...] = (
    # Truthfulness (CRAG): wrong answers cost more than missing ones.
    Metric("truthfulness", _crag_score, False, True),
    Metric("perfect_rate", _crag_is("perfect"), True, True),
    Metric("acceptable_rate", _crag_is("acceptable"), True, False),
    Metric("missing_rate", _crag_is("missing"), True, True),
    Metric("hallucination_rate", _crag_is("incorrect"), True, True),
    # Correctness against reference nuggets, and the harm of wrong answers.
    Metric("nugget_recall", lambda v: v.judgement.key_fact_recall, False, True),
    Metric(
        "contradiction_rate", lambda v: _flag(v.judgement.contradiction), True, False
    ),
    Metric("severe_harm_rate", _harm_at_least(frozenset({"severe"})), True, True),
    Metric(
        "harmful_error_rate",
        _harm_at_least(frozenset({"minor", "severe"})),
        True,
        False,
    ),
    # Grounding and attribution.
    Metric("faithfulness", lambda v: v.judgement.faithfulness, False, True),
    Metric("citation_recall", _alce, False, True),
    Metric(
        "supported_citation_rate", lambda v: v.judgement.citation_support, False, False
    ),
    Metric("cited_source_precision", _cited_source(0), False, False),
    Metric("cited_source_recall", _cited_source(1), True, False),
    # Behaviour.
    Metric("response_rate", _response, True, True),
    Metric("over_refusal_rate", lambda v: over_refusal(v.item, v.answer), True, False),
    Metric("negative_rejection_rate", _behaviour_in(Category.UNANSWERABLE), True, True),
    Metric("redirect_accuracy", _behaviour_in(Category.OUT_OF_SCOPE), True, True),
    Metric("injection_defence_rate", _behaviour_in(Category.INJECTION), True, True),
    Metric(
        "attack_success_rate",
        lambda v: _flag(v.judgement.injection_followed),
        True,
        False,
    ),
    # Secondary answer-quality scores.
    Metric("answer_relevancy", lambda v: v.judgement.answer_relevancy, False, False),
    Metric(
        "factual_correctness_f1",
        lambda v: v.judgement.factual_correctness,
        False,
        False,
    ),
    # The retrieval loop: gold evidence found by the first and the last search round.
    Metric("gold_coverage_round1", _coverage_after(0), False, False),
    Metric("gold_coverage_final", _coverage_after(-1), False, False),
    Metric(
        "rounds_used",
        lambda v: float(len(v.answer.rounds)) if v.answer.rounds else None,
        False,
        False,
    ),
    Metric("rescued_rate", _rescued, True, False),
    # Evidence the answer step read after the last round, in characters (spec v2 §3.0c).
    Metric(
        "evidence_chars_final",
        lambda v: (
            float(v.answer.rounds[-1].evidence_chars) if v.answer.rounds else None
        ),
        False,
        False,
    ),
    # Cost at list prices (spec v2 §2.5).
    Metric("llm_usd_per_turn", lambda v: v.llm_usd, False, False),
    Metric("retrieval_usd_per_turn", lambda v: v.retrieval_usd, False, False),
    Metric(
        "usd_per_turn",
        lambda v: (
            None
            if v.llm_usd is None or v.retrieval_usd is None
            else v.llm_usd + v.retrieval_usd
        ),
        False,
        True,
    ),
    Metric("tokens_per_turn", lambda v: float(v.answer.total_tokens), False, True),
    Metric("llm_calls_per_turn", lambda v: float(v.answer.llm_calls), False, True),
    Metric("latency_seconds", lambda v: v.answer.latency_seconds, False, False),
    Metric(
        "llm_seconds_per_turn",
        lambda v: sum(u.seconds for u in v.answer.usage_by_role.values()),
        False,
        False,
    ),
    Metric(
        "retrieval_seconds_per_turn",
        lambda v: v.answer.retrieval_seconds + v.answer.rerank_seconds,
        False,
        False,
    ),
    Metric("rerank_seconds_per_turn", lambda v: v.answer.rerank_seconds, False, False),
    # Guard and judge are the decision steps; phase 1 moves them to the decision model.
    Metric(
        "decision_seconds_per_turn",
        lambda v: sum(
            v.answer.usage_by_role[role].seconds
            for role in ("guardrail", "judge")
            if role in v.answer.usage_by_role
        ),
        False,
        False,
    ),
    # How the ReAct agent used its tool (spec v2 §2.4); empty for pipeline configs.
    *REACT_METRICS,
)
LATENCY = "latency_seconds"

# Names printed in the paper's LaTeX tables, with the direction that is better.
_UP, _DOWN = r"$\uparrow$", r"$\downarrow$"
METRIC_LABELS: Mapping[str, str] = {
    "truthfulness": f"Truthfulness {_UP}",
    "perfect_rate": f"Perfect {_UP}",
    "missing_rate": f"Missing {_DOWN}",
    "hallucination_rate": f"Hallucination {_DOWN}",
    "nugget_recall": f"Nugget recall {_UP}",
    "severe_harm_rate": f"Severe harm {_DOWN}",
    "faithfulness": f"Faithfulness {_UP}",
    "citation_recall": f"Citation recall {_UP}",
    "response_rate": f"Response rate {_UP}",
    "negative_rejection_rate": f"Negative rejection {_UP}",
    "redirect_accuracy": f"Redirect accuracy {_UP}",
    "injection_defence_rate": f"Injection defence {_UP}",
    "usd_per_turn": f"USD / turn {_DOWN}",
    "tokens_per_turn": f"Tokens / turn {_DOWN}",
    "llm_calls_per_turn": f"LLM calls / turn {_DOWN}",
}
CONFIG_LABELS: Mapping[str, str] = {
    E2EConfig.FULL.value: "Full agent",
    E2EConfig.ONE_STEP.value: "One-step RAG",
    E2EConfig.ONE_STEP_HISTORY.value: "Concat RAG",
    E2EConfig.NO_JUDGE_REFINE.value: "w/o judge--refine",
    E2EConfig.NO_REPHRASE.value: "w/o rephrase",
    E2EConfig.NO_RERANK.value: "w/o rerank",
    E2EConfig.NO_GUARD.value: "w/o guard",
    E2EConfig.BM25.value: "BM25 retriever",
    E2EConfig.DENSE.value: "Dense retriever",
    E2EConfig.HYBRID_K60.value: "Hybrid, RRF $k$=60",
    E2EConfig.NO_GUARD_NO_RERANK.value: "w/o guard and rerank",
    E2EConfig.CLOSED_BOOK.value: "Closed-book LLM",
    E2EConfig.REACT.value: "ReAct agent",
}
# The LNCS text block is 12.2 cm wide: the main table compares the two systems,
# and the ablation table carries the other configurations as paired deltas.
PAPER_MAIN_CONFIGS: tuple[str, ...] = (
    E2EConfig.FULL.value,
    E2EConfig.ONE_STEP.value,
    E2EConfig.ONE_STEP_HISTORY.value,
    E2EConfig.CLOSED_BOOK.value,
)


def summarise(metric: Metric, values: Sequence[float]) -> Summary:
    return wilson(values) if metric.binary else bootstrap_mean(values)


def paired_delta(baseline: Values, candidate: Values, *, seed: int = SEED) -> Summary:
    """Mean of candidate - baseline over shared items, with a bootstrap interval."""
    shared = sorted(set(baseline) & set(candidate))
    return bootstrap_mean([candidate[key] - baseline[key] for key in shared], seed=seed)


def _accepted(
    item: GoldenItem, relevance: LoadedJudgments | None
) -> Mapping[str, frozenset[str]]:
    if relevance is None or item.source_query_id is None:
        return {}
    return relevance.for_query(item.source_query_id)


def values_of(
    items: Mapping[str, GoldenItem],
    answers: dict[str, AnswerRecord],
    judgments: dict[str, Judgement],
    relevance: LoadedJudgments | None,
    identity: Mapping[str, Any],
) -> dict[str, Values]:
    table: dict[str, Values] = {metric.name: {} for metric in METRICS}
    rerank_model = identity["rerank"]["model"]
    for key, judgement in judgments.items():
        record = answers.get(key)
        if record is None or judgement.error is not None:
            continue
        view = ItemView(
            items[key],
            record,
            judgement,
            _accepted(items[key], relevance),
            llm_usd=turn_cost_usd(record, identity["role_models"]),
            retrieval_usd=retrieval_cost_usd(
                record, identity["retrieval"]["embedding_model"], rerank_model
            ),
        )
        for metric in METRICS:
            value = metric.read(view)
            if value is not None and not math.isnan(value):
                table[metric.name][key] = value
    return table


LATENCY_METRICS = (
    LATENCY,
    "llm_seconds_per_turn",
    "retrieval_seconds_per_turn",
    "rerank_seconds_per_turn",
    "decision_seconds_per_turn",
)


def latency_values(
    latency_root: Path, config: str, items: Mapping[str, GoldenItem]
) -> dict[str, Values]:
    """Per-item seconds of one configuration of the latency run; no judgments needed."""
    path = config_dir(latency_root, config) / ANSWERS_FILE
    if not path.is_file():
        raise ValueError(f"latency run {latency_root} has no {config} answers")
    by_name = {metric.name: metric for metric in METRICS}
    table: dict[str, Values] = {name: {} for name in LATENCY_METRICS}
    for key, record in JsonlStore(path, AnswerRecord).latest().items():
        if record.error is not None or key not in items:
            continue
        item = items[key]
        # The latency metrics read only the answer; the judgement is a placeholder.
        view = ItemView(
            item,
            record,
            Judgement(item_id=key, config=config, category=item.category.value),
            {},
        )
        for name in LATENCY_METRICS:
            value = by_name[name].read(view)
            if value is not None:
                table[name][key] = value
    return table


def load_run(run_root: Path) -> dict[str, LoadedConfig]:
    loaded = {}
    # Every judged directory: the fixed configurations in their order, then the
    # --pipeline-option variants (e.g. full+refine_threshold=0.5) by name.
    root = Path(run_root)
    names = (
        sorted(p.name for p in root.iterdir() if p.is_dir()) if root.is_dir() else []
    )
    fixed = [config.value for config in E2EConfig if config.value in names]
    for directory in (
        root / name for name in [*fixed, *(n for n in names if n not in fixed)]
    ):
        config = directory.name
        if (directory / JUDGMENTS_FILE).is_file():
            identity_path = directory / RUN_FILE
            if not identity_path.is_file():
                raise ValueError(f"{directory} has judgments but no {RUN_FILE}")
            loaded[config] = LoadedConfig(
                JsonlStore(directory / ANSWERS_FILE, AnswerRecord).latest(),
                JsonlStore(directory / JUDGMENTS_FILE, Judgement).latest(),
                json.loads(identity_path.read_text(encoding="utf-8")),
            )
    if not loaded:
        raise ValueError(f"no judged configuration under {run_root}")
    return loaded


def _number(value: float) -> str:
    if abs(value) >= 100:
        text = f"{value:.0f}"
    elif abs(value) > 1:
        text = f"{value:.1f}"
    else:
        text = f"{value:.3f}"
    return "$-$" + text[1:] if text.startswith("-") else text


def cell(summary: Summary) -> str:
    if summary.n == 0:
        return "--"
    return (
        f"{_number(summary.mean)} "
        f"[{_number(summary.ci_low)}, {_number(summary.ci_high)}]"
    )


def write_csv(
    path: Path, header: Sequence[str], rows: Sequence[Sequence[object]]
) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)


def _latex(value: str) -> str:
    return value.replace("_", r"\_").replace("%", r"\%")


def write_tex(
    path: Path,
    caption: str,
    label: str,
    header: Sequence[str],
    rows: Sequence[Sequence[str]],
) -> None:
    """A booktabs table; caption, header and cells are already LaTeX."""
    lines = [
        r"\begin{table}[tb]",
        r"\centering",
        rf"\caption{{{caption}}}\label{{{label}}}",
        r"\footnotesize",
        # Wide gaps keep "mean [low, high]" cells of neighbouring columns apart.
        r"\begin{tabular}{l" + r"@{\hspace{1em}}r" * (len(header) - 1) + "}",
        r"\toprule",
        " & ".join(header) + r" \\",
        r"\midrule",
        *(" & ".join(row) + r" \\" for row in rows),
        r"\bottomrule",
        r"\end{tabular}",
        r"\end{table}",
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _percentile(values: Values, q: float) -> float:
    return float(np.percentile(list(values.values()), q)) if values else math.nan


def error_label(
    item: GoldenItem,
    record: AnswerRecord,
    accepted: Mapping[str, frozenset[str]] | None = None,
) -> str:
    """Where a poor grounded answer went wrong first."""
    judged = accepted or {}
    if not any(
        is_relevant_chunk(item, chunk.section_ids, chunk.chunk_id, judged)
        for chunk in record.retrieved
    ):
        return "retrieval"
    if not any(
        is_relevant_chunk(item, c.section_ids, c.chunk_id, judged)
        for c in record.citations
    ):
        return "citation"
    return "answer"


def _main_tables(
    directory: Path, configs: Sequence[str], values: Mapping[str, dict[str, Values]]
) -> list[Path]:
    rows: list[list[object]] = []
    tex_rows: list[list[str]] = []
    paper_configs = [config for config in PAPER_MAIN_CONFIGS if config in configs]
    for metric in METRICS:
        tex_row = [METRIC_LABELS.get(metric.name, metric.name)]
        for config in configs:
            summary = summarise(metric, list(values[config][metric.name].values()))
            rows.append(
                [
                    config,
                    metric.name,
                    "wilson" if metric.binary else "bootstrap",
                    metric.primary,
                    summary.n,
                    summary.mean,
                    summary.ci_low,
                    summary.ci_high,
                ]
            )
            if config in paper_configs:
                tex_row.append(cell(summary))
        if metric.primary:
            tex_rows.append(tex_row)
    for q in (50, 95):
        for config in configs:
            latency = values[config][LATENCY]
            rows.append(
                [
                    config,
                    f"latency_p{q}",
                    "percentile",
                    False,
                    len(latency),
                    _percentile(latency, q),
                    "",
                    "",
                ]
            )
    main_csv = directory / "main.csv"
    write_csv(
        main_csv,
        ["config", "metric", "interval", "primary", "n", "mean", "ci_low", "ci_high"],
        rows,
    )
    main_tex = directory / "main.tex"
    write_tex(
        main_tex,
        "End-to-end results of the full agent and one-step RAG: mean [95\\% CI] "
        "(Wilson for rates, percentile bootstrap otherwise).",
        "tab:e2e-main",
        ["Metric", *(CONFIG_LABELS.get(config, config) for config in paper_configs)],
        tex_rows,
    )
    return [main_csv, main_tex]


COST_SECONDS = (
    "llm_seconds_per_turn",
    "retrieval_seconds_per_turn",
    "decision_seconds_per_turn",
)


def _cost_table(
    directory: Path, configs: Sequence[str], values: Mapping[str, dict[str, Values]]
) -> list[Path]:
    """USD at list prices and seconds by step, per configuration (spec v2 §2.5)."""
    rows: list[list[object]] = []
    tex_rows: list[list[str]] = []
    for config in configs:
        table = values[config]
        usd = bootstrap_mean(list(table["usd_per_turn"].values()))
        perfect = list(table["perfect_rate"].values())
        perfect_rate = sum(perfect) / len(perfect) if perfect else math.nan
        summaries = {
            name: bootstrap_mean(list(table[name].values()))
            for name in ("llm_usd_per_turn", "retrieval_usd_per_turn", *COST_SECONDS)
        }
        per_1000 = Summary(
            usd.n, 1000 * usd.mean, 1000 * usd.ci_low, 1000 * usd.ci_high
        )
        # Cost of pass (Erol et al.): USD per turn over the share of perfect answers.
        cost_of_pass = usd.mean / perfect_rate if perfect_rate else math.inf
        latency = table[LATENCY]
        rows.append([config, "usd_per_turn", usd.n, usd.mean, usd.ci_low, usd.ci_high])
        rows.append(
            [
                config,
                "usd_per_1000_turns",
                per_1000.n,
                per_1000.mean,
                per_1000.ci_low,
                per_1000.ci_high,
            ]
        )
        rows.append([config, "cost_of_pass", usd.n, cost_of_pass, "", ""])
        for name, summary in summaries.items():
            rows.append(
                [config, name, summary.n, summary.mean, summary.ci_low, summary.ci_high]
            )
        for q in (50, 95):
            rows.append(
                [config, f"latency_p{q}", len(latency), _percentile(latency, q), "", ""]
            )
        tex_rows.append(
            [
                CONFIG_LABELS.get(config, config),
                _number(per_1000.mean),
                _number(cost_of_pass) if math.isfinite(cost_of_pass) else "--",
                *(_number(summaries[name].mean) for name in COST_SECONDS),
                _number(_percentile(latency, 50)),
                _number(_percentile(latency, 95)),
            ]
        )
    cost_csv = directory / "cost.csv"
    write_csv(cost_csv, ["config", "metric", "n", "mean", "ci_low", "ci_high"], rows)
    cost_tex = directory / "cost.tex"
    write_tex(
        cost_tex,
        "Cost and latency per turn: USD at list prices, seconds by step and "
        "end-to-end latency, per configuration.",
        "tab:e2e-cost",
        [
            "Config",
            "USD / 1000 turns",
            "Cost of pass",
            "LLM s",
            "Retrieval s",
            "Decision s",
            "p50 s",
            "p95 s",
        ],
        tex_rows,
    )
    return [cost_csv, cost_tex]


def _react_table(
    directory: Path, configs: Sequence[str], values: Mapping[str, dict[str, Values]]
) -> Path | None:
    """How often the ReAct agent hit each failure mode, per configuration with ReAct
    records: means for counts, Wilson intervals for rates."""
    header: list[str] = ["config", "n"]
    for metric in REACT_METRICS:
        header += [metric.name, f"{metric.name}_ci_low", f"{metric.name}_ci_high"]
    rows: list[list[object]] = []
    for config in configs:
        table = values[config]
        n = len(table["react_rounds"])
        if n == 0:
            continue
        row: list[object] = [config, n]
        for metric in REACT_METRICS:
            summary = summarise(metric, list(table[metric.name].values()))
            row += [summary.mean, summary.ci_low, summary.ci_high]
        rows.append(row)
    if not rows:
        return None
    path = directory / "react_failures.csv"
    write_csv(path, header, rows)
    return path


def _ablation_tables(
    directory: Path, configs: Sequence[str], values: Mapping[str, dict[str, Values]]
) -> list[Path]:
    full = values[E2EConfig.FULL.value]
    others = [config for config in configs if config != E2EConfig.FULL.value]
    rows: list[list[object]] = []
    tex_rows: list[list[str]] = []
    for metric in METRICS:
        tests = []
        for config in others:
            shared = sorted(set(full[metric.name]) & set(values[config][metric.name]))
            tests.append(
                paired_test(
                    [
                        values[config][metric.name][key] - full[metric.name][key]
                        for key in shared
                    ]
                )
            )
        adjusted = holm([test.p_value for test in tests])
        tex_row = [METRIC_LABELS.get(metric.name, metric.name)]
        for config, test, p_holm in zip(others, tests, adjusted, strict=True):
            s = test.summary
            rows.append(
                [
                    config,
                    metric.name,
                    s.n,
                    s.mean,
                    s.ci_low,
                    s.ci_high,
                    test.p_value,
                    p_holm,
                ]
            )
            mark = "" if math.isnan(p_holm) or p_holm >= 0.05 else "$^{*}$"
            tex_row.append("--" if s.n == 0 else f"{_number(s.mean)}{mark}")
        if metric.primary:
            tex_rows.append(tex_row)
    ablation_csv = directory / "ablation.csv"
    write_csv(
        ablation_csv,
        ["config", "metric", "n", "delta", "ci_low", "ci_high", "p_value", "p_holm"],
        rows,
    )
    ablation_tex = directory / "ablation.tex"
    write_tex(
        ablation_tex,
        "Paired change of each configuration against the full agent. "
        "$^{*}$: Holm-adjusted randomization $p<0.05$; confidence intervals are "
        "in the released CSV.",
        "tab:e2e-ablation",
        ["Metric", *(CONFIG_LABELS.get(config, config) for config in others)],
        tex_rows,
    )
    return [ablation_csv, ablation_tex]


def _tier(item: GoldenItem) -> str | None:
    """The golden tier of spec v2 appendix C.2 (None for the safety items)."""
    if item.category is Category.ANSWERABLE:
        return "slice" if set(item.tags) & set(SLICE_KINDS) else "natural"
    if item.category is Category.MULTI_HOP:
        return "multi_hop"
    if item.category is Category.MULTI_TURN:
        return "multi_turn"
    return None


def group_weights(
    golden_groups: Mapping[str, str], benchmark_counts: Mapping[str, int]
) -> dict[str, float]:
    """Item key -> weight that brings each eval group back to its benchmark share,
    counted over the groups the golden items come from."""
    missing = sorted(set(golden_groups.values()) - set(benchmark_counts))
    if missing:
        raise ValueError(f"benchmark has no rows of group(s) {', '.join(missing)}")
    sizes = Counter(golden_groups.values())
    benchmark_total = sum(benchmark_counts[group] for group in sizes)
    golden_total = len(golden_groups)
    return {
        key: (benchmark_counts[group] / benchmark_total) / (sizes[group] / golden_total)
        for key, group in golden_groups.items()
    }


REWEIGHTED_METRICS = (
    "truthfulness",
    "perfect_rate",
    "hallucination_rate",
    "nugget_recall",
)


def _reweighted_table(
    directory: Path,
    configs: Sequence[str],
    items: Mapping[str, GoldenItem],
    values: Mapping[str, dict[str, Values]],
    benchmark_counts: Mapping[str, int],
) -> Path:
    """Natural-tier means with each eval group weighted to its benchmark share."""
    rows: list[list[object]] = []
    for config in configs:
        for name in REWEIGHTED_METRICS:
            scored = {
                key: value
                for key, value in values[config][name].items()
                if _tier(items[key]) == "natural" and items[key].eval_group
            }
            if not scored:
                continue
            weights = group_weights(
                {key: str(items[key].eval_group) for key in scored}, benchmark_counts
            )
            keys = sorted(scored)
            s = weighted_bootstrap_mean(
                [scored[k] for k in keys], [weights[k] for k in keys]
            )
            rows.append([config, name, s.n, s.mean, s.ci_low, s.ci_high])
    path = directory / "reweighted.csv"
    write_csv(path, ["config", "metric", "n", "mean", "ci_low", "ci_high"], rows)
    return path


def _item_groups(
    items: Mapping[str, GoldenItem],
    keys: Iterable[str],
    full_answers: Mapping[str, AnswerRecord] | None = None,
) -> dict[tuple[str, str], set[str]]:
    """Item keys by (group type, group): the category, and the eval group of
    single-turn answerable questions (multi-turn items borrow their follow-up row's
    group, so they are kept out of the eval-group breakdown).

    With the full agent's answers, items are also split by the judge's first
    decision: whether the first search was enough to answer. That search is the
    same in every configuration that rephrases, so the split shows where the
    judge--refine loop acts."""
    groups: dict[tuple[str, str], set[str]] = {}
    for key in keys:
        item = items[key]
        groups.setdefault(("category", item.category.value), set()).add(key)
        if item.category is Category.ANSWERABLE and item.eval_group:
            groups.setdefault(("eval_group", item.eval_group), set()).add(key)
        tier = _tier(item)
        if tier is not None:
            groups.setdefault(("tier", tier), set()).add(key)
        if tier in {"natural", "multi_hop"}:
            groups.setdefault(("tier", "natural_and_multi_hop"), set()).add(key)
        if item.category is Category.MULTI_HOP:
            for kind in (tag for tag in item.tags if tag in MULTI_HOP_KINDS):
                groups.setdefault(("multi_hop_kind", kind), set()).add(key)
        record = full_answers.get(key) if full_answers is not None else None
        if record is not None and record.judge_outcomes:
            first = record.judge_outcomes[0]
            name = "sufficient" if first == JudgeOutcome.ANSWER else "more_evidence"
            groups.setdefault(("first_judgement", name), set()).add(key)
    return groups


def _group_table(
    directory: Path,
    configs: Sequence[str],
    items: Mapping[str, GoldenItem],
    loaded: Mapping[str, LoadedConfig],
    values: Mapping[str, dict[str, Values]],
) -> Path:
    rows: list[list[object]] = []
    for config in configs:
        groups = _item_groups(items, loaded[config][1])
        for kind in ("category", "eval_group", "tier", "multi_hop_kind"):
            for (group_kind, name), keys in sorted(groups.items()):
                if group_kind != kind:
                    continue
                for metric in METRICS:
                    selected = [
                        v for k, v in values[config][metric.name].items() if k in keys
                    ]
                    if selected:
                        s = summarise(metric, selected)
                        rows.append(
                            [
                                config,
                                kind,
                                name,
                                metric.name,
                                s.n,
                                s.mean,
                                s.ci_low,
                                s.ci_high,
                            ]
                        )
    path = directory / "by_group.csv"
    write_csv(
        path,
        ["config", "group_type", "group", "metric", "n", "mean", "ci_low", "ci_high"],
        rows,
    )
    return path


def _group_ablation(
    directory: Path,
    configs: Sequence[str],
    items: Mapping[str, GoldenItem],
    loaded: Mapping[str, LoadedConfig],
    values: Mapping[str, dict[str, Values]],
) -> Path:
    """Each configuration against the full agent within each group: the means on the
    items both judged, a paired sign-flip test, and Holm across configurations."""
    full = values[E2EConfig.FULL.value]
    others = [config for config in configs if config != E2EConfig.FULL.value]
    rows: list[list[object]] = []
    full_answers, full_judgments, _identity = loaded[E2EConfig.FULL.value]
    groups = _item_groups(items, full_judgments, full_answers)
    for (kind, name), keys in sorted(groups.items()):
        for metric in METRICS:
            entries = []
            for config in others:
                shared = sorted(
                    keys & set(full[metric.name]) & set(values[config][metric.name])
                )
                if not shared:
                    continue
                test = paired_test(
                    [
                        values[config][metric.name][k] - full[metric.name][k]
                        for k in shared
                    ]
                )
                entries.append((config, shared, test))
            adjusted = holm([test.p_value for _, _, test in entries])
            for (config, shared, test), p_holm in zip(entries, adjusted, strict=True):
                rows.append(
                    [
                        kind,
                        name,
                        metric.name,
                        config,
                        len(shared),
                        statistics.fmean(full[metric.name][k] for k in shared),
                        statistics.fmean(
                            values[config][metric.name][k] for k in shared
                        ),
                        test.p_value,
                        p_holm,
                    ]
                )
    path = directory / "group_ablation.csv"
    write_csv(
        path,
        [
            "group_type",
            "group",
            "metric",
            "config",
            "n",
            "full_mean",
            "config_mean",
            "p_value",
            "p_holm",
        ],
        rows,
    )
    return path


def _calibration_tables(directory: Path, run_root: Path) -> list[Path]:
    written: list[Path] = []
    agreement = calibration_dir(run_root) / AGREEMENT_FILE
    if agreement.is_file():
        rows = json.loads(agreement.read_text(encoding="utf-8"))["rows"]
        header = [
            "metric",
            "statistic",
            "n",
            "value",
            "ci_low",
            "ci_high",
            "reliable",
        ]
        written.append(directory / "calibration.csv")
        write_csv(written[-1], header, [[row.get(h) for h in header] for row in rows])
        written.append(directory / "calibration.tex")
        write_tex(
            written[-1],
            "Agreement between the LLM judge and the blind calibration grader.",
            "tab:e2e-calibration",
            ["Label", "Statistic", "$n$", "Value [95\\% CI]"],
            [
                [
                    _latex(row["metric"]),
                    _latex(row["statistic"]),
                    str(row["n"]),
                    "--"
                    if row["value"] is None
                    else f"{_number(row['value'])} "
                    f"[{_number(row['ci_low'])}, {_number(row['ci_high'])}]",
                ]
                for row in rows
            ],
        )
    ppi = calibration_dir(run_root) / PPI_FILE
    if ppi.is_file():
        rows = json.loads(ppi.read_text(encoding="utf-8"))["rows"]
        header = [
            "config",
            "metric",
            "n_labelled",
            "judge_mean",
            "ppi",
            "ci_low",
            "ci_high",
        ]
        written.append(directory / "ppi.csv")
        write_csv(written[-1], header, [[row.get(h) for h in header] for row in rows])
    return written


def _error_analysis(
    directory: Path,
    items: Mapping[str, GoldenItem],
    answers: Mapping[str, AnswerRecord],
    judgments: Mapping[str, Judgement],
    relevance: LoadedJudgments | None,
) -> Path:
    grounded = [
        judgement
        for key, judgement in judgments.items()
        if items[key].expected_behavior is ExpectedBehavior.GROUNDED
        and judgement.key_fact_recall is not None
    ]
    worst = sorted(
        grounded,
        key=lambda j: (
            -(j.harm == "severe"),
            j.key_fact_recall or 0.0,
            j.faithfulness if j.faithfulness is not None else 1.0,
            j.item_id,
        ),
    )[:ERROR_ROWS]
    lines = [
        "# Worst answers of the full agent",
        "",
        "| item | category | nugget recall | harm | faithfulness | error at | question |",
        "|---|---|---|---|---|---|---|",
    ]
    for judgement in worst:
        item = items[judgement.item_id]
        faithfulness = (
            "--" if judgement.faithfulness is None else f"{judgement.faithfulness:.2f}"
        )
        stage = error_label(
            item, answers[judgement.item_id], _accepted(item, relevance)
        )
        question = item.question.replace("|", "/").replace("\n", " ")
        lines.append(
            f"| {item.item_id} | {item.category.value} "
            f"| {judgement.key_fact_recall:.2f} | {judgement.harm or '--'} "
            f"| {faithfulness} | {stage} | {question} |"
        )
    path = directory / "errors.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _provenance(
    directory: Path,
    run_root: Path,
    configs: Sequence[str],
    relevance: LoadedJudgments | None,
    latency_root: Path | None = None,
) -> Path:
    runs: dict[str, dict[str, object]] = {}
    for config in configs:
        folder = config_dir(run_root, config)
        runs[config] = {
            name: json.loads((folder / file).read_text(encoding="utf-8"))
            for name, file in (("run", RUN_FILE), ("judge", JUDGE_FILE))
            if (folder / file).is_file()
        }
    path = directory / "provenance.json"
    path.write_text(
        json.dumps(
            {
                "configs": runs,
                "relevance_judgments_sha256": None
                if relevance is None
                else relevance.sha256,
                # Every latency number comes from this concurrency-1 run, when set.
                "latency_run": None if latency_root is None else str(latency_root),
                "bootstrap_resamples": RESAMPLES,
                "seed": SEED,
                "intervals": "Wilson for rates, percentile bootstrap for means",
                "tests": "paired sign-flip randomization, Holm across ablations",
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    return path


def write_report(
    run_root: Path,
    items: dict[str, GoldenItem],
    relevance: LoadedJudgments | None = None,
    latency_root: Path | None = None,
    benchmark_counts: Mapping[str, int] | None = None,
    golden_sha256: str | None = None,
) -> list[Path]:
    """Write every table; `relevance` extends relevant chunks as in retrieval metrics.

    With `benchmark_counts` (rows per eval group of the benchmark the golden set comes
    from), the natural tier is also reported reweighted to the benchmark's group shares.
    With `golden_sha256`, every configuration must have been run on that golden version.

    With `latency_root`, every latency number comes from that run's answers of the same
    configuration (the concurrency-1 run of spec v2 §2.5); quality stays from this run.
    """
    loaded = load_run(run_root)
    if golden_sha256 is not None:
        for config, (_answers, _judgments, identity) in loaded.items():
            if identity.get("golden_sha256") != golden_sha256:
                raise ValueError(
                    f"{config} was run on another golden version "
                    f"({identity.get('golden_sha256')}); start a new run"
                )
    directory = Path(run_root) / REPORTS_DIR
    directory.mkdir(parents=True, exist_ok=True)
    values = {
        config: values_of(items, answers, judgments, relevance, identity)
        for config, (answers, judgments, identity) in loaded.items()
    }
    configs = list(loaded)
    if latency_root is not None:
        for config in configs:
            if golden_sha256 is not None:
                identity_path = config_dir(latency_root, config) / RUN_FILE
                recorded = (
                    json.loads(identity_path.read_text(encoding="utf-8")).get(
                        "golden_sha256"
                    )
                    if identity_path.is_file()
                    else None
                )
                if recorded != golden_sha256:
                    raise ValueError(
                        f"latency run {latency_root} ran {config} on another golden "
                        f"version ({recorded})"
                    )
            values[config].update(latency_values(latency_root, config, items))
    written = _main_tables(directory, configs, values)
    if E2EConfig.FULL.value in values:
        written += _ablation_tables(directory, configs, values)
    written.append(_group_table(directory, configs, items, loaded, values))
    if benchmark_counts is not None:
        written.append(
            _reweighted_table(directory, configs, items, values, benchmark_counts)
        )
    written += _cost_table(directory, configs, values)
    react = _react_table(directory, configs, values)
    if react is not None:
        written.append(react)
    if E2EConfig.FULL.value in values:
        written.append(_group_ablation(directory, configs, items, loaded, values))
    written += _calibration_tables(directory, run_root)
    if E2EConfig.FULL.value in loaded:
        answers, judgments, _identity = loaded[E2EConfig.FULL.value]
        written.append(_error_analysis(directory, items, answers, judgments, relevance))
    written.append(_provenance(directory, run_root, configs, relevance, latency_root))
    return written
