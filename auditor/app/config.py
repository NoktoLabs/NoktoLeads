"""
config.py — every tunable number lives here, read from environment variables.

LESSON: Never hard-code secrets or environment-specific values.
- Secrets (API keys) come from env vars so they never land in git.
- Timeouts/limits come from env vars so you can tune prod without a code change.
We use a frozen dataclass instead of pydantic-settings to keep dependencies small.
"""

import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # optional: load a local .env file during development
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass


def _int(name: str, default: int) -> int:
    return int(os.getenv(name, default))


@dataclass(frozen=True)
class Settings:
    # Google PageSpeed Insights. Works without a key but you'll get rate-limited fast.
    # Free key: https://developers.google.com/speed/docs/insights/v5/get-started
    psi_api_key: str | None = os.getenv("PSI_API_KEY") or None
    psi_timeout_s: int = _int("PSI_TIMEOUT_S", 90)       # PSI often takes 20-40s

    # Vision LLM (any OpenAI-compatible /chat/completions endpoint). See .env.example.
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://api.deepinfra.com/v1/openai")
    llm_api_key: str | None = os.getenv("LLM_API_KEY") or None
    llm_model: str = os.getenv("LLM_MODEL", "meta-llama/Llama-4-Maverick-17B-128E-Instruct-FP8")
    llm_timeout_s: int = _int("LLM_TIMEOUT_S", 60)

    # Frontend: Nokto's WhatsApp number for "Talk to Nokto" (digits only, with country code)
    nokto_whatsapp: str = os.getenv("NOKTO_WHATSAPP", "")

    # Browser
    nav_timeout_ms: int = _int("NAV_TIMEOUT_MS", 30_000)
    max_links_to_check: int = _int("MAX_LINKS_TO_CHECK", 20)
    max_extra_pages: int = _int("MAX_EXTRA_PAGES", 2)  # contact/about pages rendered for trust checks

    # Storage
    data_dir: Path = field(default_factory=lambda: Path(os.getenv("DATA_DIR", "data")))

    # Safety: set to "1" ONLY for local tests against localhost.
    allow_private_hosts: bool = os.getenv("ALLOW_PRIVATE_HOSTS") == "1"

    @property
    def screenshot_dir(self) -> Path:
        return self.data_dir / "screenshots"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "audits.db"


settings = Settings()
