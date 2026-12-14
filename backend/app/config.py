"""
Application configuration loaded from environment variables.
All thresholds from AGENTS.md Section 8.
"""
import ipaddress
import os
import pathlib
from urllib.parse import urlparse
from dotenv import load_dotenv
from pydantic import ConfigDict, Field, field_validator
from pydantic_settings import BaseSettings

_root_env = pathlib.Path(__file__).resolve().parent.parent.parent / ".env"
_backend_env = pathlib.Path(__file__).resolve().parent.parent / ".env"
if _backend_env.exists():
    load_dotenv(_backend_env)
if _root_env.exists():
    load_dotenv(_root_env)


def normalize_dashboard_url(value: object) -> str:
    """Normalize a configured dashboard URL to an HTTP(S) URL without trailing slash."""
    raw = str(value).strip() if value is not None else ""
    if not raw:
        return "http://localhost:5173"
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    return raw.rstrip("/")


def is_public_url(url: str) -> bool:
    """Return True when url points to a public HTTP(S) host allowed in Telegram URL buttons."""
    if not url:
        return False
    parsed = urlparse(url if url.startswith(("http://", "https://")) else f"https://{url}")
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        return not (ip.is_loopback or ip.is_private or ip.is_unspecified or ip.is_link_local or ip.is_reserved)
    except ValueError:
        return "." in host


def _default_dashboard_url() -> str:
    raw = (
        os.getenv("DASHBOARD_URL")
        or (f"https://{os.getenv('VERCEL_PROJECT_PRODUCTION_URL')}" if os.getenv("VERCEL_PROJECT_PRODUCTION_URL") else "")
        or (f"https://{os.getenv('VERCEL_URL')}" if os.getenv("VERCEL_URL") else "")
        or "http://localhost:5173"
    )
    return normalize_dashboard_url(raw)


class Settings(BaseSettings):
    model_config = ConfigDict(env_file=(".env", str(_root_env), str(_backend_env)), env_file_encoding="utf-8", extra="ignore")

    # Database
    database_url: str = "sqlite+aiosqlite:///./kumbh.db"

    # Telegram (required only for M7)
    telegram_bot_token: str = ""
    telegram_webhook_secret: str = ""

    # Web Dashboard URL (for Telegram bot & chat redirection, supports Vercel and custom domains)
    dashboard_url: str = Field(default_factory=_default_dashboard_url)

    @field_validator("dashboard_url", mode="before")
    @classmethod
    def _validate_dashboard_url(cls, value: object) -> str:
        raw = str(value).strip() if value is not None else ""
        if not raw:
            return _default_dashboard_url()
        return normalize_dashboard_url(raw)

    # LLM (optional)
    gemini_api_key: str = ""

    # Operator authentication & demo controls
    operator_api_key: str = ""
    demo_mode: bool = False
    cors_origins: str = "http://localhost:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [o.strip() for o in self.cors_origins.split(",") if o.strip()]
        return origins or ["http://localhost:5173"]

    # Simulator
    sim_tick_seconds: int = 5
    sim_minutes_per_tick: float = 1.0
    max_density: float = 6.0
    outflow_rate_per_min: float = 0.03

    # Alerts
    alert_cooldown_minutes: int = 10

    # Risk thresholds (p/m²) — per AGENTS.md Section 8
    # green  < 1.0 | yellow 1.0-2.5 | orange 2.5-4.0 | red >= 4.0
    density_yellow: float = 1.0
    density_orange: float = 2.5
    density_red: float = 4.0
    forecast_window_minutes: int = 30


settings = Settings()
