"""
config.py — every setting comes from environment variables (.env in development).

LESSON: Keep secrets and per-machine choices out of the code.
The same code runs on your laptop, in the eval runner and on Render; only the
.env file changes. Never commit .env (it's in .gitignore); commit .env.example.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # python-dotenv is optional: plain environment variables work too
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parent.parent


def _flag(name: str, default: str = "0") -> bool:
    return os.getenv(name, default).strip().lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    # LLM: any OpenAI-compatible endpoint with tool calling (same block as the auditor's .env)
    llm_base_url: str = os.getenv("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    llm_model: str = os.getenv("LLM_MODEL", "gemini-2.5-flash")
    llm_api_key: str = os.getenv("LLM_API_KEY", "")
    llm_timeout_s: float = float(os.getenv("LLM_TIMEOUT_S", "60"))
    llm_temperature: float = float(os.getenv("LLM_TEMPERATURE", "0.3"))

    # The Website Auditor's API (run it with `uvicorn app.main:app` in Website-Auditor/)
    auditor_base_url: str = os.getenv("AUDITOR_BASE_URL", "http://127.0.0.1:8000")

    # Where knowledge, data and fixtures live
    knowledge_dir: Path = ROOT / "knowledge"
    data_dir: Path = Path(os.getenv("DATA_DIR", str(ROOT / "data")))
    fixtures_dir: Path = ROOT / "tests" / "fixtures"

    # Sales-call slots (Asia/Kolkata). Google Calendar replaces this on Day 5+.
    call_minutes: int = int(os.getenv("CALL_MINUTES", "15"))
    work_days: str = os.getenv("WORK_DAYS", "0,1,2,3,4,5")  # Mon=0 .. Sat=5
    work_start_hour: int = int(os.getenv("WORK_START_HOUR", "11"))
    work_end_hour: int = int(os.getenv("WORK_END_HOUR", "18"))

    # Prices marked `status: draft` in knowledge/pricing.yaml are hidden from the agent
    # unless this is on. Turn it on ONLY for local testing, never for real leads.
    allow_draft_prices: bool = field(default_factory=lambda: _flag("ALLOW_DRAFT_PRICES"))

    # Agent limits
    max_tool_rounds: int = int(os.getenv("MAX_TOOL_ROUNDS", "6"))
    history_messages: int = int(os.getenv("HISTORY_MESSAGES", "30"))

    @property
    def db_path(self) -> Path:
        return self.data_dir / "sales.db"


settings = Settings()
