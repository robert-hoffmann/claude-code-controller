"""Pytest configuration for backend platform-compatibility markers."""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import os

# ============================================================================
# Third-Party Packages
# ============================================================================
import pytest


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Skip POSIX-only tests on non-POSIX platforms.

    Args:
        items: Collected pytest items for this test run.
    """

    if os.name == "posix":
        return

    skip_posix_only = pytest.mark.skip(reason="requires POSIX platform support")
    for item in items:
        if "posix_only" in item.keywords:
            item.add_marker(skip_posix_only)
