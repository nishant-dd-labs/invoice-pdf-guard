"""Runtime settings, read from environment variables or a local .env file."""

from pathlib import Path
from typing import Literal, Self

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_ignore_empty=True, extra="ignore")

    mode: Literal["mock", "live"] = "mock"
    output_dir: Path = Path("output")
    db_path: Path = Path("output/ledger.db")

    llm_api_url: str | None = None
    llm_api_key: SecretStr | None = None
    llm_model: str | None = None

    google_sheet_id: str | None = None
    google_service_account_file: Path | None = None
    slack_webhook_url: SecretStr | None = None

    @model_validator(mode="after")
    def require_live_credentials(self) -> Self:
        """Fail at startup rather than on the first invoice."""
        if self.mode == "live":
            required = (
                "llm_api_url",
                "llm_api_key",
                "llm_model",
                "google_sheet_id",
                "google_service_account_file",
            )
            missing = [name.upper() for name in required if getattr(self, name) is None]
            if missing:
                raise ValueError(f"MODE=live requires {', '.join(missing)}")
        return self
