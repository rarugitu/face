"""The database tables. After changing them, add a migration: see "Commands" in AGENTS.md."""

from datetime import datetime
from enum import StrEnum

from pgvector.sqlalchemy import VECTOR
from sqlalchemy import (
    ARRAY,
    REAL,
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    Double,
    Enum,
    ForeignKey,
    Identity,
    Index,
    LargeBinary,
    MetaData,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Role(StrEnum):
    OWNER = "owner"
    FAMILY = "family"


class SourceKind(StrEnum):
    FOLDER = "folder"
    UPLOADS = "uploads"


class PhotoKind(StrEnum):
    PHOTO = "photo"
    MOVIE = "movie"


class FolderProblem(StrEnum):
    """Why the last check of a folder changed nothing."""

    UNAVAILABLE = "unavailable"
    EMPTY = "empty"


class DecidedBy(StrEnum):
    SOFTWARE = "software"
    USER = "user"


class LookalikeChoiceKind(StrEnum):
    FAVOURITE = "favourite"  # the best of its group
    OTHER = "other"  # was there when somebody chose the favourite
    KEPT = "kept"  # stays too, and is no longer part of its group


class AnswerKind(StrEnum):
    YES = "yes"
    NO = "no"
    NOT_SURE = "not sure"


class BackupProblem(StrEnum):
    """Why the last nightly backup failed. The web interface turns these into sentences."""

    FOLDER = "folder"  # the NAS is off or not connected, or lets nobody write
    NO_SPACE = "no space"
    DAMAGED = "damaged"  # what arrived on the NAS is not what was sent
    FAILED = "failed"


class JobState(StrEnum):
    WAITING = "waiting"
    DONE = "done"
    SKIPPED = "skipped"


def values(kind: type[StrEnum]) -> list[str]:
    return [option.value for option in kind]


def one_of(kind: type[StrEnum], name: str) -> Enum:
    """Text that must be one of the listed values. Easier to extend than a Postgres enum."""
    return Enum(
        kind,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=values,
    )


class Table(DeclarativeBase):
    # Fixed names, so that later migrations can refer to them.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {  # noqa: RUF012  # read by SQLAlchemy
        int: BigInteger,
        str: Text,
        bytes: LargeBinary,
        float: Double,
        datetime: DateTime(timezone=True),
    }


class User(Table):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("name <> ''", name="name_not_empty"),
        Index("uq_users_name", func.lower(text("name")), unique=True),
        # The first account has a password. Everyone else logs in through iam.
        CheckConstraint(
            "(role = 'owner') = (password_hash IS NOT NULL)"
            " AND (role = 'family') = (iam_id IS NOT NULL)",
            name="way_to_log_in",
        ),
        CheckConstraint("role = 'owner' OR iam_name IS NULL", name="only_owner_has_two_names"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    name: Mapped[str]
    password_hash: Mapped[str | None]
    iam_id: Mapped[str | None] = mapped_column(unique=True)
    # The owner's name in iam, from their latest login there. The password still needs "name".
    iam_name: Mapped[str | None]
    # What people see. Never use it to find an account.
    shown_name: Mapped[str] = mapped_column(
        Computed(
            "CASE WHEN lower(iam_name) <> lower(name) THEN iam_name || ' (' || name || ')'"
            " ELSE name END",
            persisted=True,
        )
    )
    role: Mapped[Role] = mapped_column(one_of(Role, "role"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class LoginSession(Table):
    """A browser that is logged in. Its cookie holds the token, and this only a hash of it."""

    __tablename__ = "sessions"

    token_hash: Mapped[bytes] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"), index=True)
    expires_at: Mapped[datetime]
    iam_token: Mapped[str | None]  # what iam said, for logging out there too


class HelperAttempt(Table):
    """A command that wants to help with scanning (S6), and waits until the owner allows it."""

    __tablename__ = "helper_attempts"

    secret_hash: Mapped[bytes] = mapped_column(primary_key=True)  # only the command knows it
    code_hash: Mapped[bytes] = mapped_column(unique=True)  # the owner types it
    expires_at: Mapped[datetime]
    asked_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # The owner, once they have allowed it.
    user_id: Mapped[int | None] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))


class HelperLogin(Table):
    """A command that helps with scanning. Its token is good for nothing else.

    Not in `sessions`, so that nobody can mix up the two kinds of login.
    """

    __tablename__ = "helper_logins"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    token_hash: Mapped[bytes] = mapped_column(unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey(User.id, ondelete="CASCADE"))
    started_at: Mapped[datetime] = mapped_column(server_default=func.now())
    expires_at: Mapped[datetime]


class VisitorAccess(Table):
    """Whether people may look at the library without a login. Without a row, they may not."""

    __tablename__ = "visitor_access"
    __table_args__ = (CheckConstraint("id = 1", name="only_one"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    is_open: Mapped[bool]


class FailedLogin(Table):
    """Slows down guessing. The name is hashed, and may belong to nobody."""

    __tablename__ = "failed_logins"

    name_hash: Mapped[bytes] = mapped_column(primary_key=True)
    failures: Mapped[int]
    last_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Source(Table):
    """A connected folder, or the uploads. Its real path comes from the settings."""

    __tablename__ = "sources"

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    kind: Mapped[SourceKind] = mapped_column(one_of(SourceKind, "kind"))
    name: Mapped[str] = mapped_column(unique=True)
    check_requested_at: Mapped[datetime | None]  # empty once the scanner has done it
    checked_at: Mapped[datetime | None]
    problem: Mapped[FolderProblem | None] = mapped_column(one_of(FolderProblem, "problem"))


class Place(Table):
    """A town from GeoNames, with the number GeoNames gave it. `places.py` loads them."""

    __tablename__ = "places"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    name: Mapped[str]
    country_code: Mapped[str]
    latitude: Mapped[float] = mapped_column(index=True)
    longitude: Mapped[float]
    # Only for districts. Photos taken there belong to the city.
    city_id: Mapped[int | None] = mapped_column(ForeignKey("places.id"), index=True)
    # Decides which names the map shows first. 0 when GeoNames does not know it.
    population: Mapped[int] = mapped_column(server_default=text("0"), index=True)


class Photo(Table):
    """One distinct picture or movie, however many files hold it."""

    __tablename__ = "photos"
    __table_args__ = (
        CheckConstraint("octet_length(content_hash) = 32", name="content_hash_is_sha256"),
        CheckConstraint("width > 0 AND height > 0", name="size_is_positive"),
        CheckConstraint(
            "(latitude IS NULL) = (longitude IS NULL)"
            " AND latitude BETWEEN -90 AND 90 AND longitude BETWEEN -180 AND 180",
            name="coordinates_are_valid",
        ),
        CheckConstraint("copy_of <> id", name="is_no_copy_of_itself"),
        CheckConstraint(
            "(kind = 'movie') = (length_ms IS NOT NULL)"
            " AND (kind = 'movie') = (preview_at_ms IS NOT NULL)"
            " AND length_ms >= 0 AND preview_at_ms >= 0",
            name="only_movies_have_a_length",
        ),
        Index(None, "copy_of", postgresql_where=text("copy_of IS NOT NULL")),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    content_hash: Mapped[bytes] = mapped_column(unique=True)
    kind: Mapped[PhotoKind] = mapped_column(
        one_of(PhotoKind, "kind"), server_default=PhotoKind.PHOTO.value
    )
    # Only for movies: how long it is, and which moment its preview shows. In thousandths of a
    # second, like all times in a movie.
    length_ms: Mapped[int | None]
    preview_at_ms: Mapped[int | None]
    # Of the upright photo.
    width: Mapped[int]
    height: Mapped[int]
    # What the camera's clock showed. Most cameras do not record a time zone.
    taken_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=False), index=True)
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    place_id: Mapped[int | None] = mapped_column(
        ForeignKey(Place.id, ondelete="SET NULL"), index=True
    )
    added_at: Mapped[datetime] = mapped_column(server_default=func.now())
    # The model and limits its faces were last matched with. Empty when they never were.
    matched_with: Mapped[str | None]
    match_again: Mapped[bool] = mapped_column(server_default=text("false"))
    # The photo that is shown instead, because it is the same picture in another size or format.
    # Empty for all that are shown. See `copies.py`, which can work this out again.
    copy_of: Mapped[int | None] = mapped_column(ForeignKey("photos.id", ondelete="SET NULL"))


class PhotoLook(Table):
    """What a photo looks like, for finding copies of it. Can be made again from the preview."""

    __tablename__ = "photo_looks"

    photo_id: Mapped[int] = mapped_column(
        ForeignKey(Photo.id, ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    # Empty for photos that are too small or too plain to say whether another one is the same.
    look: Mapped[list[float] | None] = mapped_column(VECTOR(192))
    # The version of the comparison. Empty until the photo has been compared with all others.
    compared_with: Mapped[str | None]
    # It is a copy of another photo, but people said different things about the faces in the two.
    disagrees: Mapped[bool] = mapped_column(server_default=text("false"))


class DifferentPicture(Table):
    """A person said that a photo is not the same picture as another one. The software never puts
    the two together again. Undoing it deletes the row."""

    __tablename__ = "different_pictures"
    __table_args__ = (
        UniqueConstraint("photo_id", "other_id"),
        CheckConstraint("photo_id <> other_id", name="are_two_photos"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey(Photo.id, ondelete="CASCADE"))
    # The one that was shown instead.
    other_id: Mapped[int] = mapped_column(ForeignKey(Photo.id, ondelete="CASCADE"), index=True)
    # Empty once that user's account is removed. The answer stays.
    user_id: Mapped[int | None] = mapped_column(ForeignKey(User.id, ondelete="SET NULL"))
    said_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Lookalike(Table):
    """Which photos look alike, such as the shots of a burst (G1). Can be worked out again.

    Not the same as `photo_looks`: copies are one picture, and lists hide all but one. Photos that
    look alike are different pictures, and every list shows them.
    """

    __tablename__ = "lookalikes"

    photo_id: Mapped[int] = mapped_column(
        ForeignKey(Photo.id, ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    # Made for every photo, also for small and plain ones. Empty until the preview was there.
    look: Mapped[list[float] | None] = mapped_column(VECTOR(192))
    # The version of the comparison. Empty until the photo has been compared with all others.
    compared_with: Mapped[str | None]
    # Only a number that the photos of a group share. Empty for a photo that stands alone.
    group_id: Mapped[int | None] = mapped_column(index=True)


class PhotoFile(Table):
    """Where a photo was found. The photo is unknown until the file has been read."""

    __tablename__ = "photo_files"
    __table_args__ = (UniqueConstraint("source_id", "path"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    source_id: Mapped[int] = mapped_column(ForeignKey(Source.id))
    photo_id: Mapped[int | None] = mapped_column(
        ForeignKey(Photo.id, ondelete="CASCADE"), index=True
    )
    path: Mapped[str]  # relative to the source, so that a library can move to another computer
    size: Mapped[int]
    modified_ns: Mapped[int]
    missing_since: Mapped[datetime | None]


class LookalikeChoice(Table):
    """What people decided about a photo that looks like others (G4). No scan changes it (P5).

    It belongs to the photo and not to the group, because the software can change the groups.
    """

    __tablename__ = "lookalike_choices"
    __table_args__ = (
        CheckConstraint("choice = 'favourite' OR photo_file_id IS NULL", name="only_one_is_ticked"),
        CheckConstraint(
            "(choice = 'other') = (favourite_id IS NOT NULL)", name="others_have_a_favourite"
        ),
    )

    photo_id: Mapped[int] = mapped_column(
        ForeignKey(Photo.id, ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    choice: Mapped[LookalikeChoiceKind] = mapped_column(one_of(LookalikeChoiceKind, "choice"))
    # Only for a favourite with several files of the same content: the one to keep. Not a foreign
    # key, because people have to choose again when that file is gone, however it went.
    photo_file_id: Mapped[int | None]
    # Only for the others: the favourite that somebody saw next to this photo. It can be gone too.
    favourite_id: Mapped[int | None]
    # How many files the photo had then. Nobody has seen those that came later.
    files: Mapped[int]
    # Empty once that user's account is removed. The choice stays.
    user_id: Mapped[int | None] = mapped_column(ForeignKey(User.id, ondelete="SET NULL"))
    chosen_at: Mapped[datetime] = mapped_column(server_default=func.now())


class UploadedFile(Table):
    """What an upload is, wherever its file is and whatever that is called."""

    __tablename__ = "uploads"
    __table_args__ = (
        CheckConstraint("octet_length(content_hash) = 32", name="content_hash_is_sha256"),
    )

    photo_file_id: Mapped[int] = mapped_column(
        ForeignKey(PhotoFile.id, ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    content_hash: Mapped[bytes] = mapped_column(
        unique=True
    )  # known before the scan, unlike a photo
    name: Mapped[str]  # the one it came with


class Uploader(Table):
    """Who uploaded a file. Several people can upload the same photo, and it is stored once."""

    __tablename__ = "uploaders"
    __table_args__ = (UniqueConstraint("photo_file_id", "user_id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    photo_file_id: Mapped[int] = mapped_column(ForeignKey(PhotoFile.id, ondelete="CASCADE"))
    # Empty once that user's account is removed. The row stays, because it still says that someone
    # else uploaded the photo.
    user_id: Mapped[int | None] = mapped_column(ForeignKey(User.id, ondelete="SET NULL"))


class UnfinishedDeletion(Table):
    """A file below the uploads that has to go, because the library does not hold it.

    Written together with the deletion itself, so that a crash or a disk that refuses cannot make
    anyone forget the file. Also written before a new upload gets its place, and removed once the
    library holds it. A path is never here and in `photo_files` at the same time.
    """

    __tablename__ = "unfinished_deletions"
    __table_args__ = (
        CheckConstraint("octet_length(content_hash) = 32", name="content_hash_is_sha256"),
    )

    # Relative to the uploads. A whole folder if it is only a hash, as versions before 0012 did it.
    path: Mapped[str] = mapped_column(primary_key=True)
    # What the file looked like, because somebody may have put another one there since.
    content_hash: Mapped[bytes]
    size: Mapped[int | None]
    modified_ns: Mapped[int | None]
    asked_at: Mapped[datetime] = mapped_column(server_default=func.now())
    not_before: Mapped[datetime | None]  # an upload is getting this place right now


class Face(Table):
    """Positions are fractions of the upright photo, from 0 to 1.

    In a movie, this is one moment: a face that stays in view for a while. The position, landmarks
    and vector are those of its best picture, which `Storage.still` keeps.
    """

    __tablename__ = "faces"
    __table_args__ = (
        CheckConstraint(
            '0 <= "left" AND "left" < "right" AND "right" <= 1'
            " AND 0 <= top AND top < bottom AND bottom <= 1",
            name="position_is_inside_photo",
        ),
        CheckConstraint("cardinality(landmarks) = 10", name="landmarks_are_five_points"),
        CheckConstraint(
            "num_nulls(seen_from_ms, seen_at_ms, seen_to_ms) IN (0, 3)"
            " AND 0 <= seen_from_ms AND seen_from_ms <= seen_at_ms AND seen_at_ms <= seen_to_ms",
            name="moment_is_valid",
        ),
        Index(None, "copy_of", postgresql_where=text("copy_of IS NOT NULL")),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    photo_id: Mapped[int] = mapped_column(ForeignKey(Photo.id, ondelete="CASCADE"), index=True)
    left: Mapped[float]
    top: Mapped[float]
    right: Mapped[float]
    bottom: Mapped[float]
    # Eyes, nose and corners of the mouth, as x and y in turn. A new face model needs them to
    # line up the face without finding it again. They can lie just outside the photo.
    landmarks: Mapped[list[float]] = mapped_column(ARRAY(Double))
    confidence: Mapped[float]
    # Only in movies: when the face came, when its best picture was, and when it went.
    seen_from_ms: Mapped[int | None]
    seen_at_ms: Mapped[int | None]
    seen_to_ms: Mapped[int | None]
    # The same face in the photo that is shown instead of this one. Answers count for that face.
    copy_of: Mapped[int | None] = mapped_column(ForeignKey("faces.id", ondelete="SET NULL"))


class FaceVector(Table):
    """What a face looks like to one model. Never compare vectors from different models."""

    __tablename__ = "face_vectors"

    face_id: Mapped[int] = mapped_column(ForeignKey(Face.id, ondelete="CASCADE"), primary_key=True)
    model: Mapped[str] = mapped_column(primary_key=True)  # name and version
    vector: Mapped[list[float]] = mapped_column(VECTOR())


class Person(Table):
    """Without a name, this is a group of similar faces that nobody has named yet."""

    __tablename__ = "people"
    __table_args__ = (CheckConstraint("name <> ''", name="name_not_empty"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    name: Mapped[str | None]
    hidden: Mapped[bool] = mapped_column(server_default=text("false"))
    # The main picture that a user chose. It counts only while that face belongs to this person.
    main_face_id: Mapped[int | None] = mapped_column(
        ForeignKey(Face.id, ondelete="SET NULL"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class FacePerson(Table):
    """Who each face is now. Can be rebuilt from the vectors and the answers."""

    __tablename__ = "face_people"

    face_id: Mapped[int] = mapped_column(ForeignKey(Face.id, ondelete="CASCADE"), primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey(Person.id, ondelete="CASCADE"), index=True)
    decided_by: Mapped[DecidedBy] = mapped_column(one_of(DecidedBy, "decided_by"))
    similarity: Mapped[float | None] = mapped_column(REAL)


class OpenQuestion(Table):
    """A doubtful match to ask people about. Can be rebuilt, like `face_people`."""

    __tablename__ = "questions"

    face_id: Mapped[int] = mapped_column(ForeignKey(Face.id, ondelete="CASCADE"), primary_key=True)
    person_id: Mapped[int] = mapped_column(ForeignKey(Person.id, ondelete="CASCADE"), index=True)
    similarity: Mapped[float] = mapped_column(REAL)


class Answer(Table):
    """What people said. The newest answer for a face and person counts, unless it was undone.

    The database refuses to change an answer, and refuses to delete a face or person that has
    answers. Code that is asked to delete one has to delete its answers first, on purpose.
    """

    __tablename__ = "answers"
    __table_args__ = (Index(None, "face_id", "person_id", "id"),)

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    face_id: Mapped[int] = mapped_column(ForeignKey(Face.id))
    person_id: Mapped[int] = mapped_column(ForeignKey(Person.id), index=True)
    answer: Mapped[AnswerKind] = mapped_column(one_of(AnswerKind, "answer"))
    # Empty once that user's account is removed. The answer stays.
    user_id: Mapped[int | None] = mapped_column(ForeignKey(User.id, ondelete="SET NULL"))
    answered_at: Mapped[datetime] = mapped_column(server_default=func.now())


class UndoneAnswer(Table):
    """An answer that no longer counts, as if it was never given. The one before it does again.

    The answer itself stays as it was, and disappears only together with its photo or person.
    """

    __tablename__ = "undone_answers"

    answer_id: Mapped[int] = mapped_column(
        ForeignKey(Answer.id, ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey(User.id, ondelete="SET NULL"))
    undone_at: Mapped[datetime] = mapped_column(server_default=func.now())


class ScanJob(Table):
    """The waiting list of the scanner."""

    __tablename__ = "scan_jobs"
    __table_args__ = (
        Index("ix_scan_jobs_waiting", "id", postgresql_where=text("state = 'waiting'")),
        CheckConstraint("state <> 'skipped' OR reason IS NOT NULL", name="skipped_has_reason"),
    )

    id: Mapped[int] = mapped_column(Identity(), primary_key=True)
    photo_file_id: Mapped[int] = mapped_column(
        ForeignKey(PhotoFile.id, ondelete="CASCADE"), unique=True
    )
    state: Mapped[JobState] = mapped_column(
        one_of(JobState, "state"), server_default=JobState.WAITING.value
    )
    attempts: Mapped[int] = mapped_column(server_default=text("0"))
    reason: Mapped[str | None]  # why the file was skipped
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now())


class Lease(Table):
    """A waiting file that a helper works on. Everyone else leaves it alone until the lease ends."""

    __tablename__ = "leases"

    job_id: Mapped[int] = mapped_column(
        ForeignKey(ScanJob.id, ondelete="CASCADE"), primary_key=True, autoincrement=False
    )
    # Whoever ends the login ends its leases in the same step.
    helper_id: Mapped[int] = mapped_column(
        ForeignKey(HelperLogin.id, ondelete="CASCADE"), index=True
    )
    key: Mapped[str] = mapped_column(unique=True)  # random, and new each time
    ends_at: Mapped[datetime]
    # The file as it was when the work started.
    size: Mapped[int]
    modified_ns: Mapped[int]
    # Of what the server sent. Empty until the helper has all of it.
    content_hash: Mapped[bytes | None]


class NightlyBackup(Table):
    """How the nightly backups are doing. One row at most, see `nightly.py`.

    Not in a backup, because it is about the folder on the NAS and not about the library.
    """

    __tablename__ = "nightly_backup"
    __table_args__ = (CheckConstraint("id = 1", name="only_one"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    tried_at: Mapped[datetime]
    problem: Mapped[BackupProblem | None] = mapped_column(one_of(BackupProblem, "problem"))
    good_at: Mapped[datetime | None]  # what the last good one holds is from this moment
    good_size: Mapped[int | None]


class PreviewSpace(Table):
    """How much space the previews take. One row at most. The scanner adds it up regularly."""

    __tablename__ = "preview_space"
    __table_args__ = (CheckConstraint("id = 1", name="only_one"),)

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    size: Mapped[int]
    counted_at: Mapped[datetime]
