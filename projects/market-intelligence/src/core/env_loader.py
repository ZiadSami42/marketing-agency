"""Zero-dependency .env loader for the Agency Intelligence Platform."""

from __future__ import annotations

import os
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = ROOT_DIR.parents[1]


def load_env(env_path: Path | None = None, override: bool = False) -> dict[str, str]:
    """Load key=value pairs from .env into os.environ without printing secrets."""
    if env_path is not None:
        target = env_path
    else:
        target = (ROOT_DIR / ".env") if (ROOT_DIR / ".env").exists() else (REPO_ROOT / ".env")
    loaded: dict[str, str] = {}
    if not target.exists():
        return loaded

    for raw_line in target.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key and (override or key not in os.environ):
            os.environ[key] = value
        if key:
            loaded[key] = value
    return loaded


def get_key_pool(env_vars: list[str]) -> list[str]:
    """Return non-empty API keys from the requested environment variable names."""
    load_env()
    keys: list[str] = []
    for var in env_vars:
        val = os.environ.get(var, "").strip()
        if val:
            keys.append(val)
    return keys
