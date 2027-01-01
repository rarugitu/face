"""All settings come from environment variables that start with FACE_."""

from pathlib import Path
from typing import Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from face import quiet


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FACE_", env_ignore_empty=True)

    database_url: SecretStr  # secret because it contains the password
    web_dir: Path | None = None  # the built web interface
    photos_dir: Path | None = None  # the connected folder, which is only ever read
    # Instead of that one: every folder in this one is connected as a photo folder of its own.
    photo_folders_dir: Path | None = None
    storage_dir: Path | None = None  # for uploads and previews, which the app may change
    uploads_dir: Path | None = None  # for uploads, when they are on another disk, such as a NAS
    # Where nightly backups go. Only the program that makes them gets this, never the website.
    backups_dir: Path | None = None
    # Whether there should be nightly backups. The website then warns when there is no good one.
    nightly_backups: bool = False
    # How often to look for new photos in the connected folder without being asked. 0 means never.
    check_folder_minutes: float = Field(default=15, ge=0)
    # When not to do that, such as 21:00-7:00, so that the disks of a NAS can sleep.
    quiet_hours: str | None = None
    # Such as Europe/Berlin. For the quiet hours, and for the many movies that store only the time
    # in UTC.
    time_zone: str | None = None
    models_dir: Path | None = None  # the face models, which are part of the image
    host: str = "127.0.0.1"
    port: int = 8080
    # Names of the website besides 127.0.0.1 and localhost, with spaces or commas between them.
    # Requests for other names are refused.
    allowed_hosts: str = ""
    # Where people open the website, such as https://face.example.com. Only needed for iam, and only
    # when that is not this computer.
    address: str | None = None
    # The login service for everyone but the first account, such as https://iam.example.com.
    iam_address: str | None = None
    iam_client: str = "face"  # what iam calls this app

    @field_validator("address", "iam_address")
    @classmethod
    def without_slash(cls, address: str | None) -> str | None:
        return address.rstrip("/") if address else None

    @model_validator(mode="after")
    def one_or_several_folders(self) -> Self:
        if self.photos_dir and self.photo_folders_dir:
            raise ValueError("only one of FACE_PHOTOS_DIR and FACE_PHOTO_FOLDERS_DIR can be set")
        return self

    @model_validator(mode="after")
    def quiet_hours_make_sense(self) -> Self:
        if self.time_zone:
            quiet.find_zone(self.time_zone)
        self.quiet()
        return self

    def quiet(self) -> quiet.QuietHours | None:
        if not self.quiet_hours:
            return None
        if not self.time_zone:  # a container has no clock of its own home
            raise ValueError("FACE_QUIET_HOURS needs FACE_TIME_ZONE, such as Europe/Berlin")
        return quiet.read(self.quiet_hours, self.time_zone)
