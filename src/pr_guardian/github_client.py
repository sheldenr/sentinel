"""GitHub REST API client and webhook signature verification."""

import hashlib
import hmac

import httpx


def verify_webhook_signature(payload: bytes, signature_header: str, secret: str) -> bool:
    """Verify GitHub X-Hub-Signature-256 header using constant-time comparison."""
    if not secret:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = "sha256=" + hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature_header)


def fetch_pr_diff(
    repo: str,
    pr_number: int,
    token: str,
    api_base: str = "https://api.github.com",
) -> str:
    """Fetch the unified diff of a GitHub Pull Request."""
    headers = {
        "Accept": "application/vnd.github.v3.diff",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"

    url = f"{api_base.rstrip('/')}/repos/{repo}/pulls/{pr_number}"
    with httpx.Client(timeout=20.0) as client:
        resp = client.get(url, headers=headers)
        resp.raise_for_status()
        return resp.text


def post_pr_comment(
    repo: str,
    pr_number: int,
    body: str,
    token: str,
    api_base: str = "https://api.github.com",
) -> dict:
    """Post an issue/PR comment with the synthesized review summary."""
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    url = f"{api_base.rstrip('/')}/repos/{repo}/issues/{pr_number}/comments"
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(url, headers=headers, json={"body": body})
        resp.raise_for_status()
        return resp.json()
