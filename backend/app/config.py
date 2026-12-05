from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", case_sensitive=False)

    app_name: str = "OpenScope"
    app_env: str = "development"
    public_base_url: str = "http://localhost:8000"
    database_url: str = "postgresql+psycopg://openscope:openscope_dev@localhost:5432/openscope"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret_key: str = "development-only-change-me-use-32-bytes-minimum"
    data_encryption_key: str = ""
    internal_api_token: str = "development-only-internal-token"
    access_token_minutes: int = 720
    cors_origins: list[str] = ["http://localhost:8000"]
    telegram_bot_token: str = ""
    telegram_bot_name: str = ""
    admin_email: str = ""
    admin_password: str = ""
    brave_search_api_key: str = ""
    hibp_api_key: str = ""
    tineye_api_key: str = ""
    playwright_engine: str = "chromium"
    playwright_channel: str = ""
    github_client_id: str = ""
    github_client_secret: str = ""
    oauth_callback_base_url: str = "http://localhost:8000/api/v1/oauth"
    max_search_results: int = 20
    requests_per_minute: int = 60

    def production_check(self) -> None:
        if self.playwright_engine not in {"chromium", "firefox", "webkit"}:
            raise RuntimeError("PLAYWRIGHT_ENGINE must be chromium, firefox, or webkit")
        if self.playwright_channel and (self.playwright_engine != "chromium" or self.playwright_channel not in {"chrome", "msedge"}):
            raise RuntimeError("PLAYWRIGHT_CHANNEL may be chrome or msedge and requires PLAYWRIGHT_ENGINE=chromium")
        if self.app_env.lower() == "production":
            unsafe = {
                "JWT_SECRET_KEY": "development-only-change-me-use-32-bytes-minimum",
                "INTERNAL_API_TOKEN": "development-only-internal-token",
                "ADMIN_PASSWORD": "change-this-password",
            }
            bad = [name for name, value in unsafe.items() if getattr(self, name.lower()) == value]
            if bad:
                raise RuntimeError(f"Replace development secrets before production: {', '.join(bad)}")
            if not self.data_encryption_key:
                raise RuntimeError("DATA_ENCRYPTION_KEY is required in production")
            if not self.public_base_url.startswith("https://"):
                raise RuntimeError("PUBLIC_BASE_URL must use HTTPS in production")
            if not self.admin_email or not self.admin_password:
                raise RuntimeError("ADMIN_EMAIL and ADMIN_PASSWORD are required in production")


@lru_cache
def get_settings() -> Settings:
    return Settings()

