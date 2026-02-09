"""Worker broadcast tests for client-set mutation safety."""

from __future__ import annotations

import asyncio
from pathlib import Path

from python_backend.worker.main import WorkerService


class MutatingWriter:
    """Minimal stream-writer stub that can mutate service clients on drain."""

    def __init__(
        self,
        service: WorkerService,
        writer_to_remove: object | None = None,
    ) -> None:
        self._service = service
        self._writer_to_remove = writer_to_remove
        self.writes: list[bytes] = []

    def write(self, payload: bytes) -> None:
        """Record outbound payload bytes."""

        self.writes.append(payload)

    async def drain(self) -> None:
        """Optionally mutate client set during broadcast iteration."""

        if self._writer_to_remove is not None:
            self._service.clients.discard(self._writer_to_remove)  # type: ignore[arg-type]
            self._writer_to_remove = None

    def close(self) -> None:
        """Provide stream-writer compatible close method."""

    async def wait_closed(self) -> None:
        """Provide stream-writer compatible wait method."""


def test_broadcast_handles_client_set_mutation_during_iteration() -> None:
    """Broadcast should tolerate client set mutation while draining writers."""

    service = WorkerService(Path("/tmp/ccc-test.sock"))

    second = MutatingWriter(service)
    first = MutatingWriter(service, writer_to_remove=second)
    service.clients = {first, second}  # type: ignore[assignment]

    asyncio.run(service._broadcast("agent.message", {"agent": "agent-1"}))

    assert len(first.writes) == 1
    assert len(second.writes) == 1
    assert second not in service.clients
