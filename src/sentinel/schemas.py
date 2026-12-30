"""Pydantic schemas and LangGraph state definitions."""

import operator
from enum import Enum
from typing import Annotated, TypedDict

from pydantic import BaseModel, Field


class Severity(str, Enum):
    """Severity level for a code review finding."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


SEVERITY_RANK: dict[Severity, int] = {
    Severity.CRITICAL: 0,
    Severity.HIGH: 1,
    Severity.MEDIUM: 2,
    Severity.LOW: 3,
    Severity.INFO: 4,
}


class ReviewFinding(BaseModel):
    """Single actionable finding emitted by a specialist review agent."""

    agent: str = Field(..., description="Specialist agent name (e.g. security, bugs, maintainability)")
    severity: Severity
    file_path: str
    line_hint: str = ""
    title: str
    description: str
    suggestion: str = ""


class FileDiff(BaseModel):
    """Parsed representation of a single file in a unified diff."""

    file_path: str
    added_lines: list[str] = Field(default_factory=list)
    removed_lines: list[str] = Field(default_factory=list)
    patch: str = ""


class ReviewDecision(str, Enum):
    """Lifecycle status of a stateful PR review."""

    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    POSTED = "posted"


class ReviewState(TypedDict):
    """Shared state passed through the LangGraph workflow."""

    thread_id: str
    repo: str
    pr_number: int | None
    raw_diff: str
    parsed_files: list[FileDiff]
    findings: Annotated[list[ReviewFinding], operator.add]
    summary_markdown: str
    human_approved: bool | None
    reviewer_note: str
    status: ReviewDecision
    error: str | None
