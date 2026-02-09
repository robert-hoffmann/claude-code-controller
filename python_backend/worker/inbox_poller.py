"""Periodic inbox polling utility for worker/controller integration."""

from __future__ import annotations

# ============================================================================
# Standard Library
# ============================================================================
import asyncio
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

# ============================================================================
# Project-Specific
# ============================================================================
from .inbox import parse_message, read_unread


@dataclass(slots=True)
class PollEvent:
    """Container for raw and parsed inbox message forms.

    Attributes:
        raw: Original inbox entry.
        parsed: Parsed structured message payload.
    """

    raw: dict[str, Any]
    parsed: dict[str, Any]


class InboxPoller:
    """Run a resilient polling loop over unread inbox messages.

    Args:
        team_name: Team identifier.
        agent_name: Inbox name to poll.
        on_events: Async callback receiving parsed poll events.
        poll_interval: Delay between polls in seconds.
    """

    def __init__(
        self,
        team_name: str,
        agent_name: str,
        on_events: Callable[[list[PollEvent]], Awaitable[None]],
        poll_interval: float = 0.5,
    ) -> None:
        self.team_name = team_name
        self.agent_name = agent_name
        self.poll_interval = poll_interval
        self._on_events = on_events
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        """Start poll loop task when not already running."""

        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._run(), name="inbox-poller")

    async def stop(self) -> None:
        """Signal poll loop to stop and wait for task completion."""

        self._stop.set()
        if self._task:
            await self._task
            self._task = None

    async def poll_once(self) -> list[PollEvent]:
        """Poll unread messages once and forward parsed events.

        Returns:
            list[PollEvent]: Polled events for this cycle.
        """

        unread = read_unread(self.team_name, self.agent_name)
        if not unread:
            return []
        events = [PollEvent(raw=raw, parsed=parse_message(raw)) for raw in unread]
        await self._on_events(events)
        return events

    async def _run(self) -> None:
        """Execute the resilient poll loop until stop is requested."""

        while not self._stop.is_set():
            try:
                await self.poll_once()
            except Exception:
                # Polling should be resilient; errors are surfaced by controller.
                pass
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self.poll_interval)
            except asyncio.TimeoutError:
                continue
