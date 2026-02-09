from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class Settings:
    socket_path: Path = Path(os.getenv("CCC_SOCKET_PATH", "/tmp/ccc_worker.sock"))
    api_host: str = os.getenv("CCC_API_HOST", "127.0.0.1")
    api_port: int = int(os.getenv("CCC_API_PORT", "3456"))
    log_level: str = os.getenv("CCC_LOG_LEVEL", "INFO")
    reconnect_delay_seconds: float = float(
        os.getenv("CCC_RECONNECT_DELAY_SECONDS", "1.0")
    )


settings = Settings()
