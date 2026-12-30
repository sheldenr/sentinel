# PR-Guardian

A **stateful multi-agent Pull Request reviewer** built with **LangGraph**, **FastAPI**, **SQLite checkpointing**, and **Pydantic**.

Instead of a single LLM prompt, `pr-guardian` orchestrates specialized review agents in parallel, synthesizes and deduplicates findings into structured schemas, and **pauses for Human-in-the-Loop (HITL) approval** before posting any review to GitHub.

## Architecture

```
Diff / GitHub Webhook ─▶ [Diff Parser] ─┬─▶ [Security Agent]     ─┐
                                        ├─▶ [Bug & Logic Agent]  ─┼─▶ [Synthesizer] ─▶ ⏸ HITL Interrupt ─▶ [GitHub PR Poster]
                                        └─▶ [Maintainability]    ─┘         ▲
                                                                      SQLite Checkpointer
```

### Key Engineering Features
- **Persistent Stateful Execution (SQLite Checkpointer):** Persists review threads in SQLite (`pr_guardian.db`) so paused HITL reviews survive process/server restarts.
- **Specialized Parallel Agents:** Dedicated Security, Bug/Logic, and Maintainability reviewers with strict Pydantic output schemas.
- **GitHub Webhook & PR Posting:** `POST /webhooks/github` verifies `X-Hub-Signature-256` HMAC signatures, fetches PR diffs, and posts approved reviews back to GitHub PRs via `GITHUB_TOKEN`.
- **Deterministic Offline Mode & Eval Suite:** Run and test the entire workflow offline (`LLM_PROVIDER=mock`) or with OpenAI-compatible APIs (`LLM_PROVIDER=openai`).

## Evaluation Benchmark (`examples/eval_benchmark.json`)

Evaluated in `mock` mode across 5 benchmark PRs (`uv run pr-guardian eval`):

| Mode | Cases | Precision | Recall | F1 | Avg Latency (ms) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `single-agent-baseline` (security-only) | 5 | 100.00% | 37.50% | 54.55% | 0.04 |
| `multi-agent-pr-guardian` (3-agent graph) | 5 | 100.00% | 87.50% | 93.33% | 4.46 |

## Quick Start

```bash
# 1. Install dependencies
uv sync --extra dev

# 2. Run tests and linter
uv run pytest -v
uv run ruff check .

# 3. Run the evaluation benchmark
uv run pr-guardian eval --benchmark examples/eval_benchmark.json

# 4. Review a sample diff via CLI
uv run pr-guardian review --diff-file examples/sample.diff

# 5. Start the API server
uv run uvicorn pr_guardian.api:app --reload
```

## Failure Modes & Limitations
- **Large Diffs:** Diffs exceeding `MAX_DIFF_CHARS` are truncated to stay within model context limits.
- **GitHub API Errors:** Network or auth errors during `post_review` are captured in `state.error` without losing the approved review state.
- **Human-in-the-Loop Gate:** No external GitHub comment is posted unless explicitly approved via `/reviews/{thread_id}/approve`.
