from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    jwt_secret: str = Field(min_length=32)

    access_token_minutes: int = 15
    refresh_token_days: int = 30
    pairing_code_minutes: int = 10
    consent_timeout_seconds: int = 60
    session_max_minutes: int = 240
    reconnect_grace_seconds: float = 30
    ws_auth_timeout_seconds: float = 10
    ws_idle_timeout_seconds: float = 60

    cookie_secure: bool = True
    # Turn off once your accounts exist, so strangers cannot sign up.
    allow_registration: bool = True
    enable_docs: bool = True
    # Built dashboard files; served by the API when present.
    static_dir: str = "static"
    render_external_url: str = ""  # set by Render
    allowed_origins: str = "http://localhost:5173"

    stun_urls: str = "stun:stun.l.google.com:19302"
    turn_urls: str = ""
    turn_shared_secret: str = ""

    @field_validator("database_url")
    @classmethod
    def use_async_driver(cls, value: str) -> str:
        # Hosting providers hand out postgres:// or postgresql:// URLs.
        for prefix in ("postgres://", "postgresql://"):
            if value.startswith(prefix):
                return "postgresql+asyncpg://" + value[len(prefix):]
        return value

    @property
    def origin_list(self) -> list[str]:
        external = [self.render_external_url.rstrip("/")] if self.render_external_url else []
        return split_csv(self.allowed_origins) + external


def split_csv(value: str) -> list[str]:
    return [item.strip() for item in value.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
