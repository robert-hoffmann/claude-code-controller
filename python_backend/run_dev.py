"""Development helper that launches worker and API subprocesses together."""

from __future__ import annotations

import asyncio
import signal
import subprocess
import sys
from pathlib import Path


def _python() -> str:
    """Return active interpreter path used to launch subprocesses.

    Returns:
        str: Current Python executable path.
    """

    return sys.executable


async def main() -> None:
    """Run worker and API until process receives an interrupt/terminate signal."""

    root = Path(__file__).resolve().parent.parent

    worker = subprocess.Popen([_python(), "-m", "python_backend.worker.main"], cwd=root)
    api = subprocess.Popen([_python(), "-m", "python_backend.api.main"], cwd=root)

    stop = asyncio.Event()

    def _stop(*_args: object) -> None:
        stop.set()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    await stop.wait()

    for proc in (api, worker):
        if proc.poll() is None:
            proc.terminate()

    await asyncio.sleep(1.0)

    for proc in (api, worker):
        if proc.poll() is None:
            proc.kill()


if __name__ == "__main__":
    asyncio.run(main())
