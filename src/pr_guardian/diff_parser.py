"""Unified diff parser with size-guard truncation."""

from pr_guardian.schemas import FileDiff


def parse_unified_diff(raw_diff: str, max_chars: int = 24000) -> list[FileDiff]:
    """Parse a unified git diff into per-file FileDiff objects."""
    if not raw_diff.strip():
        return []

    truncated = raw_diff[:max_chars]
    files: list[FileDiff] = []
    current_path: str | None = None
    added: list[str] = []
    removed: list[str] = []
    patch_lines: list[str] = []

    def _flush() -> None:
        if current_path is not None:
            files.append(
                FileDiff(
                    file_path=current_path,
                    added_lines=added.copy(),
                    removed_lines=removed.copy(),
                    patch="\n".join(patch_lines),
                )
            )

    for line in truncated.splitlines():
        if line.startswith("diff --git "):
            _flush()
            added.clear()
            removed.clear()
            patch_lines = [line]
            parts = line.split(" b/")
            current_path = parts[-1] if len(parts) > 1 else "unknown"
            continue

        if current_path is None:
            if line.startswith("+++ b/"):
                current_path = line[6:].strip()
            else:
                continue

        patch_lines.append(line)
        if line.startswith(("+++ ", "--- ")):
            continue
        if line.startswith("+"):
            added.append(line[1:])
        elif line.startswith("-"):
            removed.append(line[1:])

    _flush()
    return files
