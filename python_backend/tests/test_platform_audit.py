"""Platform boundary audit tests for backend runtime modules."""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import re
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
PYTHON_BACKEND_DIR = REPO_ROOT / "python_backend"
RUNTIME_DIR = PYTHON_BACKEND_DIR


def _runtime_python_files() -> list[Path]:
    """Return runtime Python files, excluding tests.

    Returns:
        list[Path]: Python source files under `python_backend` except tests.
    """

    files: list[Path] = []
    for path in RUNTIME_DIR.rglob("*.py"):
        if "tests" in path.parts:
            continue
        files.append(path)
    return files


def _files_matching(pattern: str) -> set[Path]:
    """Find runtime files containing the given regex pattern.

    Args:
        pattern: Regular expression used to detect platform-specific primitives.

    Returns:
        set[Path]: Files where the pattern appears.
    """

    matcher = re.compile(pattern)
    matches: set[Path] = set()
    for path in _runtime_python_files():
        if matcher.search(path.read_text("utf-8")):
            matches.add(path)
    return matches


def test_posix_only_primitives_remain_within_approved_modules() -> None:
    """Ensure POSIX-only primitives stay isolated to known runtime modules."""

    checks: list[tuple[str, str, set[Path]]] = [
        (
            "asyncio.start_unix_server",
            r"\basyncio\.start_unix_server\b",
            {PYTHON_BACKEND_DIR / "worker" / "main.py"},
        ),
        (
            "asyncio.open_unix_connection",
            r"\basyncio\.open_unix_connection\b",
            {PYTHON_BACKEND_DIR / "api" / "ipc_client.py"},
        ),
        (
            "fcntl usage",
            r"\bimport\s+fcntl\b",
            {PYTHON_BACKEND_DIR / "worker" / "inbox.py"},
        ),
        (
            "pexpect.spawn",
            r"\bpexpect\.spawn\b",
            {PYTHON_BACKEND_DIR / "worker" / "process_manager.py"},
        ),
    ]

    for label, pattern, allowed_files in checks:
        matched_files = _files_matching(pattern)
        unexpected_files = matched_files - allowed_files

        assert not unexpected_files, (
            f"Unexpected {label} usage in: "
            f"{', '.join(sorted(str(path.relative_to(REPO_ROOT)) for path in unexpected_files))}"
        )
