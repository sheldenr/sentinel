"""Evaluation harness comparing single-agent baseline vs. multi-agent PR-Guardian."""

import json
import time
from dataclasses import dataclass
from pathlib import Path

from pr_guardian.config import Settings, get_settings
from pr_guardian.diff_parser import parse_unified_diff
from pr_guardian.graph import build_review_graph
from pr_guardian.llm import build_llm_client
from pr_guardian.schemas import ReviewDecision, ReviewFinding


@dataclass(frozen=True)
class EvalMetrics:
    """Precision, recall, F1, and average latency for an evaluation run."""

    mode: str
    cases: int
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1: float
    avg_latency_ms: float


def _score_case(
    predicted: list[ReviewFinding],
    expected: list[dict[str, str]],
) -> tuple[int, int, int]:
    matched_expected: set[int] = set()
    tp = 0
    fp = 0

    for finding in predicted:
        title_lower = finding.title.lower()
        match_idx = next(
            (
                idx
                for idx, exp in enumerate(expected)
                if idx not in matched_expected
                and exp["agent"] == finding.agent
                and exp["keyword"].lower() in title_lower
            ),
            None,
        )
        if match_idx is not None:
            matched_expected.add(match_idx)
            tp += 1
        else:
            fp += 1

    fn = len(expected) - len(matched_expected)
    return tp, fp, fn


def _aggregate(mode: str, cases: int, tp: int, fp: int, fn: int, total_ms: float) -> EvalMetrics:
    precision = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) > 0 else 0.0
    return EvalMetrics(
        mode=mode,
        cases=cases,
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1=round(f1, 4),
        avg_latency_ms=round(total_ms / max(cases, 1), 2),
    )


def run_benchmark(benchmark_path: Path, settings: Settings | None = None) -> list[EvalMetrics]:
    """Run benchmark comparing single-agent security-only baseline vs. full multi-agent graph."""
    cfg = settings or get_settings()
    cases = json.loads(benchmark_path.read_text(encoding="utf-8"))
    llm = build_llm_client(cfg)

    # 1. Single-agent baseline (security only)
    s_tp = s_fp = s_fn = 0
    s_ms = 0.0
    for case in cases:
        t0 = time.perf_counter()
        parsed = parse_unified_diff(case["diff"], max_chars=cfg.max_diff_chars)
        preds = llm.analyze("security", parsed)
        s_ms += (time.perf_counter() - t0) * 1000
        tp, fp, fn = _score_case(preds, case["expected"])
        s_tp += tp
        s_fp += fp
        s_fn += fn

    # 2. Full Multi-Agent PR-Guardian (in-memory SQLite checkpointer)
    eval_cfg = cfg.model_copy(update={"checkpoint_db_path": ":memory:"})
    graph = build_review_graph(settings=eval_cfg)
    m_tp = m_fp = m_fn = 0
    m_ms = 0.0
    for idx, case in enumerate(cases):
        t0 = time.perf_counter()
        thread_id = f"eval-{idx}"
        config = {"configurable": {"thread_id": thread_id}}
        graph.invoke(
            {
                "thread_id": thread_id,
                "repo": case["repo"],
                "pr_number": idx + 1,
                "raw_diff": case["diff"],
                "parsed_files": [],
                "findings": [],
                "summary_markdown": "",
                "human_approved": None,
                "reviewer_note": "",
                "status": ReviewDecision.PENDING_APPROVAL,
                "error": None,
            },
            config=config,
        )
        preds = graph.get_state(config).values["findings"]
        m_ms += (time.perf_counter() - t0) * 1000
        tp, fp, fn = _score_case(preds, case["expected"])
        m_tp += tp
        m_fp += fp
        m_fn += fn

    return [
        _aggregate("single-agent-baseline", len(cases), s_tp, s_fp, s_fn, s_ms),
        _aggregate("multi-agent-pr-guardian", len(cases), m_tp, m_fp, m_fn, m_ms),
    ]
