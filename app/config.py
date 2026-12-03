"""All settings come from environment variables or a .env file (see .env.example)."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "GuardianPulse Backend"
    database_url: str = "sqlite:///./guardianpulse.db"
    display_timezone: str = "Asia/Kolkata"  # used for times written in messages

    # --- Local language model (Ollama) ---
    llm_enabled: bool = True
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "qwen2.5:3b"
    llm_timeout_seconds: float = 8.0

    # --- Alerts ---
    # Dry-run: print what would be sent instead of sending. Forced on when credentials are missing.
    notify_dry_run: bool = False
    fcm_service_account_file: str = ""  # path to Firebase service account JSON
    # Same JSON pasted as one value (easier on hosts such as Render). Used if the file path is empty.
    fcm_service_account_json: str = ""
    fcm_project_id: str = ""  # optional when the JSON is given: read from its "project_id"
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""  # without @, used to build t.me links

    # --- Pairing ---
    pairing_code_minutes: int = 10

    # --- GPS motion-state thresholds (metres per second) ---
    still_max_mps: float = 0.5
    walking_max_mps: float = 3.0  # above this = vehicle (about 10.8 km/h)


@lru_cache
def get_settings() -> Settings:
    return Settings()
