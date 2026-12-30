"""Stateful LangGraph workflow with SQLite checkpointing, parallel agents, and HITL gate."""

import sqlite3

import httpx
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from pr_guardian.config import Settings, get_settings
from pr_guardian.diff_parser import parse_unified_diff
from pr_guardian.github_client import post_pr_comment
from pr_guardian.llm import build_llm_client
from pr_guardian.schemas import SEVERITY_RANK, ReviewDecision, ReviewFinding, ReviewState


def _deduplicate_and_sort(findings: list[ReviewFinding]) -> list[ReviewFinding]:
    seen: set[tuple[str, str, str]] = set()
    unique: list[ReviewFinding] = []
    for f in findings:
        key = (f.file_path, f.title.lower(), f.agent)
        if key not in seen:
            seen.add(key)
            unique.append(f)
    return sorted(unique, key=lambda item: SEVERITY_RANK[item.severity])


def _format_summary(findings: list[ReviewFinding]) -> str:
    if not findings:
        return "## PR-Guardian Review\n\nNo issues found across security, bug, or maintainability checks."
    lines = ["## PR-Guardian Review Summary", "", f"Found **{len(findings)}** item(s):", ""]
    for idx, f in enumerate(findings, start=1):
        lines.append(
            f"{idx}. **[{f.severity.value.upper()}] ({f.agent})** `{f.file_path}` — {f.title}\n"
            f"   - {f.description}\n"
            f"   - *Suggestion:* {f.suggestion or 'N/A'}"
        )
    return "\n".join(lines)


def create_sqlite_checkpointer(db_path: str) -> SqliteSaver:
    """Create and initialize a thread-safe SQLite checkpointer."""
    conn = sqlite3.connect(db_path, check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    return saver


def build_review_graph(
    settings: Settings | None = None,
    checkpointer: BaseCheckpointSaver | None = None,
):
    """Compile the stateful multi-agent PR review graph with HITL interrupt."""
    cfg = settings or get_settings()
    llm = build_llm_client(cfg)
    saver = checkpointer or create_sqlite_checkpointer(cfg.checkpoint_db_path)

    def parse_diff_node(state: ReviewState) -> dict:
        parsed = parse_unified_diff(state["raw_diff"], max_chars=cfg.max_diff_chars)
        return {"parsed_files": parsed, "status": ReviewDecision.PENDING_APPROVAL}

    def security_agent_node(state: ReviewState) -> dict:
        return {"findings": llm.analyze("security", state["parsed_files"])}

    def bug_agent_node(state: ReviewState) -> dict:
        return {"findings": llm.analyze("bugs", state["parsed_files"])}

    def maintainability_agent_node(state: ReviewState) -> dict:
        return {"findings": llm.analyze("maintainability", state["parsed_files"])}

    def synthesize_node(state: ReviewState) -> dict:
        ordered = _deduplicate_and_sort(state.get("findings", []))
        return {
            "summary_markdown": _format_summary(ordered),
            "status": ReviewDecision.PENDING_APPROVAL,
        }

    def post_review_node(state: ReviewState) -> dict:
        if not state.get("human_approved"):
            return {"status": ReviewDecision.REJECTED}

        pr_number = state.get("pr_number")
        if cfg.github_token and pr_number is not None:
            try:
                post_pr_comment(
                    repo=state["repo"],
                    pr_number=pr_number,
                    body=state["summary_markdown"],
                    token=cfg.github_token,
                    api_base=cfg.github_api_base_url,
                )
            except httpx.HTTPError as exc:
                return {"status": ReviewDecision.APPROVED, "error": f"GitHub post failed: {exc}"}

        return {"status": ReviewDecision.POSTED, "error": None}

    builder = StateGraph(ReviewState)
    builder.add_node("parse_diff", parse_diff_node)
    builder.add_node("security_agent", security_agent_node)
    builder.add_node("bug_agent", bug_agent_node)
    builder.add_node("maintainability_agent", maintainability_agent_node)
    builder.add_node("synthesize", synthesize_node)
    builder.add_node("post_review", post_review_node)

    builder.add_edge(START, "parse_diff")
    builder.add_edge("parse_diff", "security_agent")
    builder.add_edge("parse_diff", "bug_agent")
    builder.add_edge("parse_diff", "maintainability_agent")
    builder.add_edge("security_agent", "synthesize")
    builder.add_edge("bug_agent", "synthesize")
    builder.add_edge("maintainability_agent", "synthesize")
    builder.add_edge("synthesize", "post_review")
    builder.add_edge("post_review", END)

    return builder.compile(checkpointer=saver, interrupt_before=["post_review"])
