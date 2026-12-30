"""Tests for diff parsing, SQLite persistence, evals, and HITL execution."""

from pathlib import Path

from pr_guardian.config import Settings
from pr_guardian.diff_parser import parse_unified_diff
from pr_guardian.evals import run_benchmark
from pr_guardian.graph import build_review_graph
from pr_guardian.schemas import ReviewDecision

SAMPLE_DIFF = Path(__file__).resolve().parents[1] / "examples" / "sample.diff"
BENCHMARK_PATH = Path(__file__).resolve().parents[1] / "examples" / "eval_benchmark.json"


def test_parse_unified_diff_extracts_added_lines():
    files = parse_unified_diff(SAMPLE_DIFF.read_text(encoding="utf-8"))
    assert len(files) == 1
    assert files[0].file_path == "app/auth.py"
    assert any("API_TOKEN" in line for line in files[0].added_lines)


def test_sqlite_checkpoint_persists_across_graph_restarts(tmp_path: Path):
    db_file = str(tmp_path / "checkpoints.db")
    cfg = Settings(checkpoint_db_path=db_file)
    graph1 = build_review_graph(settings=cfg)
    config = {"configurable": {"thread_id": "persist-thread-1"}}

    graph1.invoke(
        {
            "thread_id": "persist-thread-1",
            "repo": "acme/auth",
            "pr_number": 7,
            "raw_diff": SAMPLE_DIFF.read_text(encoding="utf-8"),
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

    # Simulate process restart with a brand-new graph instance pointing at the same SQLite DB
    graph2 = build_review_graph(settings=cfg)
    paused = graph2.get_state(config)
    assert paused.values["status"] == ReviewDecision.PENDING_APPROVAL
    assert "post_review" in paused.next

    graph2.update_state(config, {"human_approved": True})
    graph2.invoke(None, config=config)
    resumed = graph2.get_state(config)
    assert resumed.values["status"] == ReviewDecision.POSTED


def test_graph_marks_rejected_when_human_declines(tmp_path: Path):
    cfg = Settings(checkpoint_db_path=str(tmp_path / "reject.db"))
    graph = build_review_graph(settings=cfg)
    config = {"configurable": {"thread_id": "test-thread-2"}}
    graph.invoke(
        {
            "thread_id": "test-thread-2",
            "repo": "acme/auth",
            "pr_number": 8,
            "raw_diff": SAMPLE_DIFF.read_text(encoding="utf-8"),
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

    graph.update_state(config, {"human_approved": False})
    graph.invoke(None, config=config)
    resumed = graph.get_state(config)
    assert resumed.values["status"] == ReviewDecision.REJECTED


def test_eval_benchmark_multi_agent_beats_single_agent():
    metrics = run_benchmark(BENCHMARK_PATH)
    assert len(metrics) == 2
    single, multi = metrics
    assert multi.f1 > single.f1
    assert multi.recall > single.recall
