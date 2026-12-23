"""Runtime settings, read from environment variables prefixed with SB_."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SB_", env_file=".env", extra="ignore")

    # "anthropic" calls the Claude API; "demo" is an offline, rule-based stand-in
    # so the widget and inbox can be tried without an API key.
    backend: Literal["anthropic", "demo"] = "anthropic"

    # Generation. The model is configurable; set SB_MODEL to change it.
    model: str = "claude-sonnet-5-5"
    effort: Literal["low", "medium", "high"] = "low"
    max_tokens: int = 2000
    refusal_fallback: bool = True
    prompt_caching: bool = True
    # Prices in US dollars per million tokens, used for the cost log.
    price_input_per_mtok: float = 2.0
    price_output_per_mtok: float = 10.0
    price_cache_read_per_mtok: float = 0.10
    price_cache_write_per_mtok: float = 2.5

    # Conversation limits.
    max_tool_rounds: int = 6
    max_message_chars: int = 1000
    max_customer_messages: int = 40
    max_failed_verifications: int = 3

    # Shop.
    shop_name: str = "Rang Bazaar"
    db_path: Path = Path("support_bot.db")
    return_window_days: int = 7

    # Web.
    agent_token: str = ""  # empty disables the agent inbox
    allowed_origins: list[str] = []
    rate_limit_per_minute: int = 20
    # Behind a reverse proxy or load balancer every request comes from the proxy's address,
    # so all customers would share one rate-limit bucket. List the proxy addresses (comma
    # separated IPs or CIDRs, or "*" when only the proxy can reach the bot) and `sbot serve`
    # takes the customer's address from X-Forwarded-For. Empty trusts only 127.0.0.1.
    forwarded_allow_ips: str = ""


def get_settings() -> Settings:
    return Settings()
