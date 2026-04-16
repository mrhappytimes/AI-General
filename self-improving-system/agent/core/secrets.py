"""Bitwarden Secrets Manager wrapper.

Requires the `bws` CLI on PATH and the env var BWS_ACCESS_TOKEN set to a
machine account token scoped to this project only.

We fetch-on-boot, cache in memory (not on disk), and refuse to fall back to
plaintext env vars if the secret manager is unreachable — fail closed, not
open. A crashed process simply re-fetches when it restarts.
"""
from __future__ import annotations

import json
import logging
import os
import subprocess
from dataclasses import dataclass
from typing import Iterable

log = logging.getLogger(__name__)


class SecretsUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class Secret:
    key: str
    value: str

    def __repr__(self) -> str:  # avoid leaking value via accidental logs
        return f"Secret(key={self.key!r}, value='***')"


class BitwardenSecrets:
    def __init__(self, project_id: str, access_token: str | None = None):
        self.project_id = project_id
        self.access_token = access_token or os.environ.get("BWS_ACCESS_TOKEN")
        if not self.access_token:
            raise SecretsUnavailable("BWS_ACCESS_TOKEN not set")
        self._cache: dict[str, str] = {}

    def _run(self, args: list[str]) -> str:
        env = {**os.environ, "BWS_ACCESS_TOKEN": self.access_token}
        try:
            out = subprocess.run(
                ["bws", "--output", "json", *args],
                capture_output=True,
                check=True,
                text=True,
                env=env,
                timeout=15,
            )
            return out.stdout
        except FileNotFoundError as e:
            raise SecretsUnavailable("bws CLI not found on PATH") from e
        except subprocess.TimeoutExpired as e:
            raise SecretsUnavailable("bws CLI timed out") from e
        except subprocess.CalledProcessError as e:
            raise SecretsUnavailable(f"bws error: {e.stderr.strip()}") from e

    def load_all(self) -> dict[str, str]:
        """Fetch every secret scoped to this project into memory."""
        raw = self._run(["secret", "list", self.project_id])
        items = json.loads(raw)
        self._cache = {item["key"]: item["value"] for item in items}
        log.info("Loaded %d secrets from Bitwarden", len(self._cache))
        return dict(self._cache)

    def get(self, key: str) -> str:
        if key not in self._cache:
            self.load_all()
        if key not in self._cache:
            raise SecretsUnavailable(f"secret {key!r} not found in project {self.project_id}")
        return self._cache[key]

    def require(self, keys: Iterable[str]) -> dict[str, str]:
        """Fetch all required keys at startup; raise if any missing. Fail-fast."""
        self.load_all()
        missing = [k for k in keys if k not in self._cache]
        if missing:
            raise SecretsUnavailable(f"missing required secrets: {missing}")
        return {k: self._cache[k] for k in keys}


REQUIRED_SECRETS = [
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_API_KEY_AUDITOR",
    "DATABASE_URL_AGENT",
    "DATABASE_URL_AUDITOR",
    "DATABASE_URL_ADMIN",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID_OWNER",
    "HETZNER_API_TOKEN",
    "R2_ACCOUNT_ID",
    "R2_ACCESS_KEY_ID",
    "R2_SECRET_ACCESS_KEY",
    "GITHUB_PAT_AGENT",
]
