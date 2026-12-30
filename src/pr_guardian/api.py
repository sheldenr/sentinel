"""FastAPI server exposing stateful PR review, HITL approval, and GitHub webhook endpoints."""

import json
import uuid

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, Field

from pr_guardian.config import get_settings
from pr_guardian.github_client import fetch_pr_diff, verify_webhook_signature
from pr_guardian.graph import build_review_graph
from pr_guardian.schemas import ReviewDecision, ReviewFinding

app = FastAPI(title="PR-Guardian", version="0.1.0")
settings = get_settings()
graph = build_review_graph(settings=settings)


class StartReviewRequest(BaseModel):
    """Payload to start a new stateful PR review."""

    repo: str = Field(..., examples=["acme/backend"])
    pr_number: int | None = Field(default=None, examples=[42])
    raw_diff: str


class ApprovalRequest(BaseModel):
    """Human-in-the-loop decision payload."""

    approved: bool
    reviewer_note: str = ""


class ReviewResponse(BaseModel):
    """Current state snapshot of a PR review thread."""

    thread_id: str
    status: ReviewDecision
    findings: list[ReviewFinding]
    summary_markdown: str
    error: str | None = None


def _snapshot_to_response(thread_id: str, values: dict) -> ReviewResponse:
    return ReviewResponse(
        thread_id=thread_id,
        status=values.get("status", ReviewDecision.PENDING_APPROVAL),
        findings=values.get("findings", []),
        summary_markdown=values.get("summary_markdown", ""),
        error=values.get("error"),
    )


def _start_review_thread(repo: str, pr_number: int | None, raw_diff: str) -> ReviewResponse:
    thread_id = str(uuid.uuid4())
    config = {"configurable": {"thread_id": thread_id}}
    initial_state = {
        "thread_id": thread_id,
        "repo": repo,
        "pr_number": pr_number,
        "raw_diff": raw_diff,
        "parsed_files": [],
        "findings": [],
        "summary_markdown": "",
        "human_approved": None,
        "reviewer_note": "",
        "status": ReviewDecision.PENDING_APPROVAL,
        "error": None,
    }
    graph.invoke(initial_state, config=config)
    state = graph.get_state(config)
    return _snapshot_to_response(thread_id, state.values)


@app.get("/health")
def health() -> dict[str, str]:
    """Liveness probe."""
    return {"status": "ok"}


@app.post("/reviews", response_model=ReviewResponse)
def start_review(req: StartReviewRequest) -> ReviewResponse:
    """Start a multi-agent PR review; pauses before posting for HITL approval."""
    return _start_review_thread(req.repo, req.pr_number, req.raw_diff)


@app.get("/reviews/{thread_id}", response_model=ReviewResponse)
def get_review(thread_id: str) -> ReviewResponse:
    """Fetch the current persisted state of a review."""
    config = {"configurable": {"thread_id": thread_id}}
    state = graph.get_state(config)
    if not state.values:
        raise HTTPException(status_code=404, detail="Review thread not found")
    return _snapshot_to_response(thread_id, state.values)


@app.post("/reviews/{thread_id}/approve", response_model=ReviewResponse)
def approve_review(thread_id: str, body: ApprovalRequest) -> ReviewResponse:
    """Resume a paused review thread with human approval or rejection."""
    config = {"configurable": {"thread_id": thread_id}}
    state = graph.get_state(config)
    if not state.values:
        raise HTTPException(status_code=404, detail="Review thread not found")

    graph.update_state(
        config,
        {
            "human_approved": body.approved,
            "reviewer_note": body.reviewer_note,
            "status": ReviewDecision.APPROVED if body.approved else ReviewDecision.REJECTED,
        },
    )
    graph.invoke(None, config=config)
    updated = graph.get_state(config)
    return _snapshot_to_response(thread_id, updated.values)


@app.post("/webhooks/github", response_model=ReviewResponse | dict[str, str])
async def github_webhook(
    request: Request,
    x_github_event: str = Header(default=""),
    x_hub_signature_256: str = Header(default=""),
):
    """Receive GitHub pull_request webhook events and start a paused review."""
    raw_body = await request.body()
    if not verify_webhook_signature(raw_body, x_hub_signature_256, settings.github_webhook_secret):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")

    if x_github_event != "pull_request":
        return {"ignored": f"event={x_github_event or 'unknown'}"}

    payload = json.loads(raw_body)
    action = payload.get("action", "")
    if action not in {"opened", "synchronize", "reopened"}:
        return {"ignored": f"action={action}"}

    repo = payload["repository"]["full_name"]
    pr_number = int(payload["pull_request"]["number"])
    raw_diff = payload.get("diff") or fetch_pr_diff(
        repo=repo,
        pr_number=pr_number,
        token=settings.github_token,
        api_base=settings.github_api_base_url,
    )
    return _start_review_thread(repo=repo, pr_number=pr_number, raw_diff=raw_diff)
