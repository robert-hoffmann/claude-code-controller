"""Environment-driven runtime settings for API and worker services."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class Settings:
    """Application settings loaded from environment variables.

    Attributes:
        socket_path: Worker IPC Unix socket path.
        api_host: HTTP bind host for FastAPI service.
        api_port: HTTP bind port for FastAPI service.
        log_level: Logging level (DEBUG/INFO/WARNING/ERROR).
        reconnect_delay_seconds: Delay between worker reconnect attempts.
    """

    socket_path: Path = Path(os.getenv("CCC_SOCKET_PATH", "/tmp/ccc_worker.sock"))
    api_host: str = os.getenv("CCC_API_HOST", "127.0.0.1")
    api_port: int = int(os.getenv("CCC_API_PORT", "3456"))
    log_level: str = os.getenv("CCC_LOG_LEVEL", "INFO")
    reconnect_delay_seconds: float = float(
        os.getenv("CCC_RECONNECT_DELAY_SECONDS", "1.0")
    )


settings = Settings()
