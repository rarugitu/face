"""All settings come from environment variables that start with FACE_."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FACE_")

    database_url: SecretStr  # secret because it contains the password
    web_dir: Path | None = None  # the built web interface
    host: str = "127.0.0.1"
    port: int = 8080
