"""Azure OpenAI settings from environment variables, with a local `.env` fallback.

The API key is a ``SecretStr``: printing or logging the settings shows ``**********``.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator

from app.models.common import StrictModel
from app.paths import REPO_ROOT

ENV_FILE = REPO_ROOT / ".env"
REQUIRED = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT")


class SettingsError(ValueError):
    """Configuration is missing or malformed. Messages never contain secret values."""


class AzureSettings(StrictModel):
    endpoint: str
    api_key: SecretStr
    deployment: str = Field(min_length=1)
    api_version: str | None = Field(default=None, description="null = Azure v1 API (no version needed).")

    @field_validator("endpoint")
    @classmethod
    def check_endpoint(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme != "https" or not parts.netloc:
            raise ValueError("must look like https://RESOURCE.openai.azure.com/")
        # Keep only the host, so a pasted full URL (.../openai/v1/) also works.
        return f"https://{parts.netloc}"


def read_env_file(path: Path) -> dict[str, str]:
    """Parse simple KEY=VALUE lines (comments, blank lines and matching quotes supported)."""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def load_settings(environ: Mapping[str, str] | None = None, env_file: Path = ENV_FILE) -> AzureSettings:
    environ = os.environ if environ is None else environ
    from_file = read_env_file(env_file)

    def get(name: str) -> str:
        return (environ.get(name) or from_file.get(name) or "").strip()

    missing = [name for name in REQUIRED if not get(name)]
    if missing:
        raise SettingsError(f"missing {', '.join(missing)}: set in {env_file} or as environment variables")
    try:
        return AzureSettings(
            endpoint=get("AZURE_OPENAI_ENDPOINT"), api_key=SecretStr(get("AZURE_OPENAI_API_KEY")),
            deployment=get("AZURE_OPENAI_DEPLOYMENT"), api_version=get("AZURE_OPENAI_API_VERSION") or None,
        )
    except ValueError:
        raise SettingsError("AZURE_OPENAI_ENDPOINT must look like https://RESOURCE.openai.azure.com/") from None
