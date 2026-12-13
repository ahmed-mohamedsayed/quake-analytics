"""Settings, read from the environment (or a .env file during development)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql://postgres:postgres@localhost:5432/quake_analytics"

    # USGS FDSN event service. Public, no key, but please do not hammer it.
    usgs_url: str = "https://earthquake.usgs.gov/fdsnws/event/1/query"
    usgs_timeout_seconds: float = 30.0
    usgs_page_limit: int = 20000

    # Ingest over HTTP is off unless a token is configured, so a public
    # deployment cannot be pointed at the API by a stranger.
    ingest_token: str | None = None

    default_window_days: int = 30
    max_window_days: int = 366
    station_radius_km: float = 500.0


@lru_cache
def get_settings() -> Settings:
    return Settings()
