"""All settings come from environment variables that start with FACE_."""

from pathlib import Path

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FACE_", env_ignore_empty=True)

    database_url: SecretStr  # secret because it contains the password
    web_dir: Path | None = None  # the built web interface
    photos_dir: Path | None = None  # the connected folder, which is only ever read
    storage_dir: Path | None = None  # for uploads and previews, which the app may change
    models_dir: Path | None = None  # the face models, which are part of the image
    host: str = "127.0.0.1"
    port: int = 8080
    # Names of the website besides 127.0.0.1 and localhost, with spaces or commas between them.
    # Requests for other names are refused.
    allowed_hosts: str = ""
