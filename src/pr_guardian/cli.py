"""Local CLI for running stateful multi-agent reviews and evaluation benchmarks."""

import argparse
import sys
import uuid
from pathlib import Path

from pr_guardian.evals import run_benchmark
from pr_guardian.graph import build_review_graph
from pr_guardian.schemas import ReviewDecision


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    parser = argparse.ArgumentParser(prog="pr-guardian", description="Stateful multi-agent PR reviewer")
    sub = parser.add_subparsers(dest="command", required=True)

    rev = sub.add_parser("review", help="Review a unified diff file")
    rev.add_argument("--diff-file", required=True, help="Path to a .diff / .patch file")
    rev.add_argument("--repo", default="local/repo", help="Repository name")
    rev.add_argument("--auto-approve", action="store_true", help="Skip interactive HITL prompt")

    ev = sub.add_parser("eval", help="Run evaluation benchmark")
    ev.add_argument("--benchmark", default="examples/eval_benchmark.json", help="Path to benchmark JSON")

    args = parser.parse_args(argv)
    if args.command == "review":
        return _run_review(Path(args.diff_file), args.repo, args.auto_approve)
    if args.command == "eval":
        return _run_eval(Path(args.benchmark))
    return 0


def _run_review(diff_path: Path, repo: str, auto_approve: bool) -> int:
    if not diff_path.exists():
        print(f"Error: diff file not found: {diff_path}", file=sys.stderr)
        return 1

    raw_diff = diff_path.read_text(encoding="utf-8")
    graph = build_review_graph()
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}

    graph.invoke(
        {
            "thread_id": thread_id,
            "repo": repo,
            "pr_number": None,
            "raw_diff": raw_diff,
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

    state = graph.get_state(config)
    print(state.values["summary_markdown"])
    print(f"\n[Thread {thread_id}] Status: {state.values['status'].value}")

    if auto_approve:
        approved = True
    else:
        answer = input("\nApprove and post review? [y/N]: ").strip().lower()
        approved = answer in {"y", "yes"}

    graph.update_state(config, {"human_approved": approved})
    graph.invoke(None, config=config)
    final_state = graph.get_state(config)
    print(f"Final status: {final_state.values['status'].value}")
    return 0


def _run_eval(benchmark_path: Path) -> int:
    if not benchmark_path.exists():
        print(f"Error: benchmark file not found: {benchmark_path}", file=sys.stderr)
        return 1

    results = run_benchmark(benchmark_path)
    print("Mode                     | Cases | Precision | Recall | F1     | Avg Latency (ms)")
    print("-------------------------+-------+-----------+--------+--------+-----------------")
    for r in results:
        print(
            f"{r.mode:<24} | {r.cases:<5} | {r.precision:<9.2%} | {r.recall:<6.2%} | "
            f"{r.f1:<6.2%} | {r.avg_latency_ms:<16.2f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
