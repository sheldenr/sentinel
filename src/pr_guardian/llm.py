"""LLM client abstraction with an offline deterministic mock and OpenAI-compatible HTTP client."""

import json
import re
from typing import Protocol

import httpx

from pr_guardian.config import Settings
from pr_guardian.schemas import FileDiff, ReviewFinding, Severity


class ReviewLLM(Protocol):
    """Protocol for specialist review agents."""

    def analyze(self, role: str, files: list[FileDiff]) -> list[ReviewFinding]:
        """Analyze parsed file diffs for a given specialist role."""
        ...


class MockReviewLLM:
    """Deterministic pattern-based reviewer for offline testing and demos."""

    def analyze(self, role: str, files: list[FileDiff]) -> list[ReviewFinding]:
        findings: list[ReviewFinding] = []
        for f in files:
            joined = "\n".join(f.added_lines)
            if role == "security":
                findings.extend(self._check_security(f.file_path, joined))
            elif role == "bugs":
                findings.extend(self._check_bugs(f.file_path, joined))
            elif role == "maintainability":
                findings.extend(self._check_maintainability(f.file_path, f.added_lines))
        return findings

    def _check_security(self, path: str, added: str) -> list[ReviewFinding]:
        results: list[ReviewFinding] = []
        if re.search(r'(api_key|secret|password|token)\s*=\s*["\'][^"\']+["\']', added, re.IGNORECASE):
            results.append(
                ReviewFinding(
                    agent="security",
                    severity=Severity.CRITICAL,
                    file_path=path,
                    title="Hardcoded credential or secret detected",
                    description="A secret-like variable appears to be assigned a literal string in added code.",
                    suggestion="Move secrets to environment variables or a secret manager (e.g. Pydantic BaseSettings).",
                )
            )
        if "shell=True" in added or "eval(" in added:
            results.append(
                ReviewFinding(
                    agent="security",
                    severity=Severity.HIGH,
                    file_path=path,
                    title="Unsafe command or code execution",
                    description="Use of `shell=True` or `eval()` can lead to command/code injection if inputs are untrusted.",
                    suggestion="Pass an argument list with `shell=False` or use `ast.literal_eval` for data parsing.",
                )
            )
        if re.search(r'SELECT\s+.*f["\']', added, re.IGNORECASE):
            results.append(
                ReviewFinding(
                    agent="security",
                    severity=Severity.CRITICAL,
                    file_path=path,
                    title="Potential SQL injection via f-string",
                    description="SQL query appears to interpolate variables directly with an f-string.",
                    suggestion="Use parameterized queries instead of string interpolation.",
                )
            )
        return results

    def _check_bugs(self, path: str, added: str) -> list[ReviewFinding]:
        results: list[ReviewFinding] = []
        if re.search(r"except\s*:", added):
            results.append(
                ReviewFinding(
                    agent="bugs",
                    severity=Severity.MEDIUM,
                    file_path=path,
                    title="Bare `except:` clause catches system exits",
                    description="A bare `except:` catches `KeyboardInterrupt` and `SystemExit`, masking real failures.",
                    suggestion="Catch specific exception types (e.g. `except ValueError:`).",
                )
            )
        if re.search(r"def\s+\w+\([^)]*=\s*(\[\]|\{\})", added):
            results.append(
                ReviewFinding(
                    agent="bugs",
                    severity=Severity.HIGH,
                    file_path=path,
                    title="Mutable default argument in function definition",
                    description="Using `[]` or `{}` as a default argument shares state across calls.",
                    suggestion="Default to `None` and initialize inside the function body.",
                )
            )
        return results

    def _check_maintainability(self, path: str, added_lines: list[str]) -> list[ReviewFinding]:
        results: list[ReviewFinding] = []
        if len(added_lines) > 80:
            results.append(
                ReviewFinding(
                    agent="maintainability",
                    severity=Severity.LOW,
                    file_path=path,
                    title="Large single-file change",
                    description=f"Added {len(added_lines)} lines in one file, which may be harder to review and test.",
                    suggestion="Consider splitting cohesive helpers into smaller modules.",
                )
            )
        if any("TODO" in line or "FIXME" in line for line in added_lines):
            results.append(
                ReviewFinding(
                    agent="maintainability",
                    severity=Severity.INFO,
                    file_path=path,
                    title="Unresolved TODO/FIXME comment",
                    description="Added code contains a TODO or FIXME marker.",
                    suggestion="Link a tracking issue or resolve before merging.",
                )
            )
        return results


class OpenAIReviewLLM:
    """OpenAI-compatible JSON-mode reviewer using httpx."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def analyze(self, role: str, files: list[FileDiff]) -> list[ReviewFinding]:
        if not files:
            return []
        prompt = self._build_prompt(role, files)
        headers = {
            "Authorization": f"Bearer {self._settings.openai_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self._settings.openai_model,
            "temperature": 0.1,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"You are a senior {role} code reviewer. Return JSON: "
                        '{"findings": [{"severity": "critical|high|medium|low|info", '
                        '"file_path": "...", "line_hint": "...", "title": "...", '
                        '"description": "...", "suggestion": "..."}]}.'
                    ),
                },
                {"role": "user", "content": prompt},
            ],
        }
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{self._settings.openai_base_url.rstrip('/')}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]

        data = json.loads(content)
        raw_findings = data.get("findings", [])
        return [ReviewFinding(agent=role, **item) for item in raw_findings]

    @staticmethod
    def _build_prompt(role: str, files: list[FileDiff]) -> str:
        sections = [f"### {f.file_path}\n```diff\n{f.patch}\n```" for f in files]
        return f"Review the following diffs strictly from a {role} perspective:\n\n" + "\n\n".join(sections)


def build_llm_client(settings: Settings) -> ReviewLLM:
    """Factory returning the configured LLM client."""
    if settings.llm_provider.lower() == "openai" and settings.openai_api_key:
        return OpenAIReviewLLM(settings)
    return MockReviewLLM()
