from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from face.settings import Settings


def connect(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        hide_parameters=True,  # errors end up in the log, which must not contain people's names
        connect_args={"connect_timeout": 3},
    )


def is_reachable(engine: Engine) -> bool:
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return False
    return True


def wait_for_other_changes(session: Session) -> None:
    """Nobody else can change files, photos, faces or people until this transaction ends."""
    session.execute(text("LOCK TABLE photo_files IN SHARE ROW EXCLUSIVE MODE"))


def limit_waiting(session: Session) -> None:
    """For the scanner: rather gives up and tries again than looking stuck."""
    session.execute(text("SET LOCAL lock_timeout = '5s'"))
