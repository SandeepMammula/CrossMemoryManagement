from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    DATABASE_URL: str
    QDRANT_URL: str
    QDRANT_API_KEY: str
    OPENAI_API_KEY: str
    GOOGLE_CLIENT_ID: str
    GOOGLE_CLIENT_SECRET: str
    REDIS_URL: str
    JWT_SECRET: str
    GOOGLE_REDIRECT_URI: str | None = None
    JWT_EXPIRATION_HOURS: int = 24
    MAX_DB_CONNECTIONS: int = 20
    MIN_DB_CONNECTIONS: int = 5

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


@lru_cache
def get_settings() -> Settings:
    return Settings()
