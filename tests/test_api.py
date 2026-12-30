"""Integration tests for FastAPI review, approval, and GitHub webhook endpoints."""

import hashlib
import hmac
import json
from pathlib import Path

from fastapi.testclient import TestClient

from pr_guardian import api
from pr_guardian.github_client import verify_webhook_signature

SAMPLE_DIFF = Path(__file__).resolve().parents[1] / "examples" / "sample.diff"
client = TestClient(api.app)


def test_health_endpoint():
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_review_and_approve_flow():
    start = client.post(
        "/reviews",
        json={
            "repo": "acme/auth",
            "pr_number": 12,
            "raw_diff": SAMPLE_DIFF.read_text(encoding="utf-8"),
        },
    )
    assert start.status_code == 200
    data = start.json()
    assert data["status"] == "pending_approval"
    assert len(data["findings"]) >= 5

    thread_id = data["thread_id"]
    fetched = client.get(f"/reviews/{thread_id}")
    assert fetched.status_code == 200
    assert fetched.json()["thread_id"] == thread_id

    approved = client.post(
        f"/reviews/{thread_id}/approve",
        json={"approved": True, "reviewer_note": "LGTM"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "posted"


def test_missing_thread_returns_404():
    resp = client.get("/reviews/does-not-exist")
    assert resp.status_code == 404


def test_github_webhook_signature_and_pr_event(monkeypatch):
    secret = "test-webhook-secret"
    monkeypatch.setattr(api.settings, "github_webhook_secret", secret)

    payload = {
        "action": "opened",
        "repository": {"full_name": "acme/auth"},
        "pull_request": {"number": 99},
        "diff": SAMPLE_DIFF.read_text(encoding="utf-8"),
    }
    raw_bytes = json.dumps(payload).encode("utf-8")
    sig = "sha256=" + hmac.new(secret.encode("utf-8"), raw_bytes, hashlib.sha256).hexdigest()

    assert verify_webhook_signature(raw_bytes, sig, secret) is True
    assert verify_webhook_signature(raw_bytes, "sha256=bad", secret) is False

    bad_resp = client.post(
        "/webhooks/github",
        content=raw_bytes,
        headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": "sha256=bad"},
    )
    assert bad_resp.status_code == 401

    ok_resp = client.post(
        "/webhooks/github",
        content=raw_bytes,
        headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": sig},
    )
    assert ok_resp.status_code == 200
    body = ok_resp.json()
    assert body["status"] == "pending_approval"
    assert len(body["findings"]) >= 5
