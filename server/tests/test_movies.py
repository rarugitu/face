"""Reading the movies of phones (M2). All of them are made up, see made_movies.py."""

import hashlib
import io
import json
import struct
import subprocess
import sys
from datetime import datetime
from fractions import Fraction
from pathlib import Path
from typing import Any, BinaryIO, Literal

import av
import numpy as np
import pytest
from av.stream import Disposition
from av.video.reformatter import Colorspace
from made_movies import MIRRORED, cut, make_movie
from PIL import Image

from face import movies
from face.movies import Movie, MoviePicture
from face.photos import SkippedPhoto, SkipReason

type Codec = Literal["h264", "hevc"]
CODECS: tuple[Codec, ...] = ("h264", "hevc")
FIXTURES = Path(__file__).parent / "fixtures"

SIZE = (160, 96)
SKIN, DARK_SKIN, GREY = (224, 172, 140), (120, 80, 60), (128, 128, 128)
SHADES = [(40 + number * 10,) * 3 for number in range(20)]


def shades(count: int = 20) -> list[Image.Image]:
    """Each a little brighter, so that the brightness tells the time."""
    return [Image.new("RGB", SIZE, shade) for shade in SHADES[:count]]


def corners() -> Image.Image:
    """Red at the top left, green at the top right, blue at the bottom left."""
    image = Image.new("RGB", SIZE, "white")
    for colour, place in (("red", (0, 0)), ("green", (112, 0)), ("blue", (0, 48))):
        image.paste(colour, (*place, place[0] + 48, place[1] + 48))
    return image


def read(data: bytes, time_zone: str | None = None) -> tuple[Movie, list[MoviePicture]]:
    movie, pictures = movies.read(io.BytesIO(data), time_zone)
    return movie, list(pictures)


def times(pictures: list[MoviePicture]) -> list[int]:
    return [picture.at_ms for picture in pictures]


def colour(picture: MoviePicture, place: tuple[int, int] = (40, 40)) -> tuple[int, ...]:
    found = picture.image.getpixel(place)
    assert isinstance(found, tuple)
    return found


def shown_image(picture: MoviePicture) -> int:
    """The number of the image from `shades` that this is."""
    return round((colour(picture)[0] - 40) / 10)


def why_skipped(data: bytes) -> SkipReason:
    with pytest.raises(SkippedPhoto) as skipped:
        read(data)
    return skipped.value.reason


def close_to(expected: tuple[int, ...], by: int) -> Any:
    return pytest.approx(expected, abs=by)


# Pictures


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize("b_frames", [0, 3])
@pytest.mark.parametrize("key_distance", [0.25, 0.5, 1, 1.4, 2, 5, 60])
def test_there_is_about_one_picture_for_each_second(
    codec: Codec, b_frames: int, key_distance: float
):
    data = make_movie(
        shades(), codec=codec, seconds=20, key_distance=key_distance, b_frames=b_frames
    )
    movie, pictures = read(data)
    assert (movie.width, movie.height, movie.length_ms) == (*SIZE, 20_000)
    assert pictures[0].at_ms == 0
    ends = [*times(pictures)[1:], 20_000]
    gaps = [after - before for before, after in zip(times(pictures), ends, strict=True)]
    assert min(gaps[:-1]) >= 700
    assert max(gaps) <= 1500
    # Every image is shown for one second, so this is the picture at that very moment.
    assert [shown_image(picture) for picture in pictures] == [
        time // 1000 for time in times(pictures)
    ]
    assert {picture.image.mode for picture in pictures} == {"RGB"}


@pytest.mark.parametrize("codec", CODECS)
def test_pictures_that_need_some_from_before_the_key_picture_are_left_out(codec: Codec):
    data = make_movie(shades(10), codec=codec, seconds=10, b_frames=3, open_gop=True)
    _, pictures = read(data)
    assert times(pictures) == [number * 1000 for number in range(10)]
    assert [shown_image(picture) for picture in pictures] == list(range(10))


@pytest.mark.parametrize("codec", CODECS)
def test_pictures_can_be_shown_at_any_distance(codec: Codec):
    """Phones take fewer pictures in the dark, and recordings of the screen only the changes."""
    moments = [0, 0.5, 0.7, 3, 9, 9.1, 9.2, 20]
    _, pictures = read(make_movie(shades(8), codec=codec, times=moments, key_distance=60))
    assert times(pictures) == [0, 3000, 9000, 20_000]
    assert [shown_image(picture) for picture in pictures] == [0, 3, 4, 7]


@pytest.mark.parametrize("codec", CODECS)
def test_the_shortest_movie_has_a_picture(codec: Codec):
    movie, pictures = read(make_movie(shades(1), codec=codec))
    assert times(pictures) == [0]
    assert movie.length_ms == 33


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize("key_distance", [1, 60])
@pytest.mark.parametrize("b_frames", [0, 3])
def test_a_movie_that_was_cut_starts_where_a_browser_starts_it(
    codec: Codec, key_distance: float, b_frames: int
):
    data = make_movie(
        shades(10), codec=codec, seconds=10, key_distance=key_distance, b_frames=b_frames
    )
    movie, pictures = read(cut(data, start=2.5, seconds=5))
    assert movie.length_ms == 5000
    assert 0 <= pictures[0].at_ms <= 100
    assert pictures[-1].at_ms < 5000
    for picture in pictures:
        assert shown_image(picture) == int(2.5 + picture.at_ms / 1000)
    _, pictures = read(cut(data, start=3.2, seconds=0.2))
    assert [shown_image(picture) for picture in pictures] == [3]


@pytest.mark.parametrize("codec", CODECS)
def test_a_movie_stored_in_many_parts_is_read_as_a_whole(codec: Codec):
    data = make_movie(
        shades(10),
        codec=codec,
        seconds=10,
        container_options={"movflags": "frag_keyframe+empty_moov"},
    )
    _, pictures = read(data)
    assert times(pictures) == [number * 1000 for number in range(10)]
    assert [shown_image(picture) for picture in pictures] == list(range(10))


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize(
    "options",
    [
        {"key_distance": 0.25},
        {"b_frames": 3, "open_gop": True},
        {"key_distance": 5, "b_frames": 3},
        {"times": [0, 0.5, 0.7, 3, 9, 9.1, 9.2, 9.3, 9.4, 20], "key_distance": 60},
        {"rotation": 90},
    ],
)
def test_pictures_can_be_read_again(codec: Codec, options: dict[str, Any]):
    options = {"seconds": 10} | options
    data = make_movie(shades(10), codec=codec, **options)
    _, pictures = read(data)
    file = io.BytesIO(data)
    assert list(movies.pictures_at(file, times(pictures))) == pictures
    for picture in pictures:
        assert list(movies.pictures_at(file, [picture.at_ms])) == [picture]
    assert list(movies.pictures_at(file, [])) == []
    assert list(movies.pictures_at(file, [1, 10**9])) == []


# Upright, in the right shape and colours


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize(
    ("options", "turn"),
    [
        ({"rotation": 0}, None),
        ({"rotation": 90}, Image.Transpose.ROTATE_270),  # Pillow turns to the left
        ({"rotation": 180}, Image.Transpose.ROTATE_180),
        ({"rotation": 270}, Image.Transpose.ROTATE_90),
        ({"matrix": MIRRORED}, Image.Transpose.FLIP_LEFT_RIGHT),
        ({"matrix": (1, 0, 0, -1)}, Image.Transpose.FLIP_TOP_BOTTOM),
        ({"matrix": (0, 1, 1, 0)}, Image.Transpose.TRANSPOSE),
        ({"matrix": (0, -1, -1, 0)}, Image.Transpose.TRANSVERSE),
    ],
)
def test_pictures_are_upright(codec: Codec, options: dict[str, Any], turn: Image.Transpose | None):
    movie, (picture,) = read(make_movie([corners()], codec=codec, **options))
    expected = corners() if turn is None else corners().transpose(turn)
    assert (movie.width, movie.height) == picture.image.size == expected.size
    width, height = expected.size
    for place in ((20, 20), (width - 20, 20), (20, height - 20), (width - 20, height - 20)):
        wanted = expected.getpixel(place)
        assert isinstance(wanted, tuple)
        assert colour(picture, place) == close_to(wanted, 8)


def test_pixels_that_are_not_square_are_stretched():
    movie, (picture,) = read(make_movie(shades(1), pixel_shape=Fraction(4, 3)))
    assert (movie.width, movie.height) == picture.image.size == (213, 96)
    movie, (picture,) = read(make_movie(shades(1), pixel_shape=Fraction(3, 4), rotation=90))
    assert (movie.width, movie.height) == picture.image.size == (128, 160)


@pytest.mark.parametrize("hdr", ["hlg", "pq"])
@pytest.mark.parametrize("wanted", [(0, 0, 0), GREY, (255, 255, 255), SKIN, DARK_SKIN])
def test_hdr_gets_normal_colours(hdr: Literal["hlg", "pq"], wanted: tuple[int, int, int]):
    image = Image.new("RGB", SIZE, wanted)
    _, (picture,) = read(make_movie([image], codec="hevc", hdr=hdr))
    assert colour(picture) == close_to(wanted, 6)


@pytest.mark.parametrize("codec", CODECS)
@pytest.mark.parametrize("colours", [Colorspace.ITU709, Colorspace.ITU601])
@pytest.mark.parametrize("full_range", [False, True])
def test_colours_are_read_as_they_were_stored(codec: Codec, colours: Colorspace, full_range: bool):
    image = Image.new("RGB", SIZE, SKIN)
    data = make_movie([image], codec=codec, colours=colours, full_range=full_range)
    _, (picture,) = read(data)
    assert colour(picture) == close_to(SKIN, 4)


def test_without_a_word_about_colours_large_movies_have_newer_ones():
    """As browsers do it. `make_movie` stores the newer colours when it does not say so."""
    _, (large,) = read(make_movie([Image.new("RGB", (1280, 720), SKIN)], colours=None))
    assert colour(large) == close_to(SKIN, 4)
    _, (small,) = read(make_movie([Image.new("RGB", SIZE, SKIN)], colours=None))
    assert colour(small) != close_to(SKIN, 4)


def test_colours_that_do_not_exist_are_ignored():
    frame = av.VideoFrame.from_image(Image.new("RGB", SIZE, GREY)).reformat(format="yuv420p")
    frame.colorspace, frame.color_primaries, frame.color_trc = 3, 3, 3  # reserved
    found = movies.to_image(frame, SIZE).getpixel((40, 40))
    assert found == close_to(GREY, 3)


# When and where


def taken_at(time_zone: str | None = None, **details: str) -> datetime | None:
    names = {
        "apple": "com.apple.quicktime.creationdate",
        "samsung": "com.samsung.android.utc_offset",
        "utc": "creation_time",
    }
    metadata = {names[name]: value for name, value in details.items()}
    movie, _ = movies.read(io.BytesIO(make_movie(shades(1), metadata=metadata)), time_zone)
    return movie.taken_at


def test_the_date_is_what_the_clock_showed():
    apple, utc = "2023-07-01T23:30:05+0900", "2023-07-01T14:30:05Z"
    assert taken_at(apple=apple, utc=utc) == datetime(2023, 7, 1, 23, 30, 5)
    assert taken_at("Europe/Berlin", apple=apple, utc=utc) == datetime(2023, 7, 1, 23, 30, 5)
    assert taken_at("Europe/Berlin", utc=utc) == datetime(2023, 7, 1, 16, 30, 5)
    winter = "2023-01-01T14:30:05Z"
    assert taken_at("Europe/Berlin", utc=winter) == datetime(2023, 1, 1, 15, 30, 5)
    assert taken_at("Europe/Berlin", utc=utc, samsung="-0330") == datetime(2023, 7, 1, 11, 0, 5)
    assert taken_at(utc=utc, samsung="+0200") == datetime(2023, 7, 1, 16, 30, 5)
    assert taken_at(utc=utc, samsung="nonsense") is None


def test_a_date_that_nobody_knows_is_left_out():
    assert taken_at("Europe/Berlin") is None
    assert taken_at(utc="2023-07-01T14:30:05Z") is None  # nobody knows where
    for never in ("1904-01-01T00:00:00Z", "1970-01-01T00:00:00Z"):
        assert taken_at("Europe/Berlin", utc=never) is None
    assert taken_at("Europe/Berlin", apple="nonsense") is None
    assert taken_at("Europe/Berlin", apple="2023-99-01T00:00:00+0200") is None


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("com.apple.quicktime.location.ISO6709", "+52.2297+021.0122+113.000/", (52.2297, 21.0122)),
        ("location", "-33.8568+151.2153/", (-33.8568, 151.2153)),
        ("location", "+00.0000+000.0000/", None),
        ("location", "+91.0000+021.0000/", None),
        ("location", "Warsaw", None),
        ("title", "+52.2297+021.0122/", None),
    ],
)
def test_the_place_is_read(name: str, value: str, expected: tuple[float, float] | None):
    movie, _ = read(make_movie(shades(1), metadata={name: value}))
    assert movie.coordinates == (expected and pytest.approx(expected))


def test_a_place_can_have_minutes_and_seconds():
    for written, expected in (
        ("+5213.8-02100.7/", (52 + 13.8 / 60, -21 - 0.7 / 60)),
        ("-521346+0210044/", (-52 - 13 / 60 - 46 / 3600, 21 + 44 / 3600)),
    ):
        assert movies.read_coordinates({"location": written}) == pytest.approx(expected)


# Movies that cannot be used


def other_movie(format: str, codec: str) -> bytes:
    file = io.BytesIO()
    with av.open(file, "w", format=format) as container:
        stream = container.add_stream(codec, rate=30)
        assert isinstance(stream, av.VideoStream)
        context = stream.codec_context
        context.width, context.height, context.pix_fmt = *SIZE, "yuv420p"
        for number in range(3):
            frame = av.VideoFrame.from_image(shades(1)[0])
            frame.pts = number
            container.mux(stream.encode(frame))
        container.mux(stream.encode(None))
    return file.getvalue()


def only_sound() -> bytes:
    file = io.BytesIO()
    with av.open(file, "w", format="mp4") as container:
        stream = container.add_stream("aac", rate=48000)
        samples = np.zeros((1, 1024), np.float32)
        silence = av.AudioFrame.from_ndarray(samples, format="fltp", layout="mono")
        silence.sample_rate = 48000
        container.mux(stream.encode(silence))
        container.mux(stream.encode(None))
    return file.getvalue()


def test_other_movies_are_unsupported():
    assert why_skipped(make_movie(shades(1), codec="mpeg4")) is SkipReason.UNSUPPORTED
    assert why_skipped(only_sound()) is SkipReason.UNSUPPORTED
    for format, codec in (("avi", "mpeg4"), ("matroska", "libx264"), ("mpeg", "mpeg2video")):
        assert why_skipped(other_movie(format, codec)) is SkipReason.UNSUPPORTED


def test_a_cover_picture_is_not_the_movie():
    cover = io.BytesIO()
    Image.new("RGB", (640, 640), "red").save(cover, "JPEG")
    file = io.BytesIO()
    with (
        av.open(io.BytesIO(make_movie(shades(3), seconds=3)), "r") as movie,
        av.open(file, "w", format="mp4") as container,
    ):
        source = movie.streams.video[0]
        picture = container.add_stream("mjpeg", rate=1)
        assert isinstance(picture, av.VideoStream)
        context = picture.codec_context
        context.width, context.height, context.pix_fmt = 640, 640, "yuvj420p"
        picture.disposition = Disposition.attached_pic
        copied = container.add_stream_from_template(source)
        packet = av.Packet(cover.getvalue())
        packet.stream, packet.pts, packet.dts = picture, 0, 0
        container.mux(packet)
        for packet in movie.demux(source):
            if packet.size:
                packet.stream = copied
                container.mux(packet)
    with av.open(io.BytesIO(file.getvalue()), "r") as made:
        assert len(made.streams.video) == 2
    _, pictures = read(file.getvalue())
    assert [shown_image(picture) for picture in pictures] == [0, 1, 2]


def test_a_movie_above_8k_is_too_large():
    assert why_skipped(make_movie([Image.new("RGB", (8256, 4480))])) is SkipReason.TOO_LARGE


def test_damaged_movies_say_so(capfd: pytest.CaptureFixture[str]):
    good = make_movie(shades(10), seconds=10)
    pictures = good.index(b"mdat") + 4
    table = good.index(b"moov")
    blank = good[:pictures] + bytes(table - 4 - pictures) + good[table - 4 :]
    for data in (b"", b"hello", bytes(1000), good[:32], good[: table - 100], good[:-1500], blank):
        assert why_skipped(data) is SkipReason.DAMAGED
    assert capfd.readouterr() == ("", "")  # nothing about the movie gets into the log


@pytest.mark.parametrize("codec", CODECS)
def test_what_is_left_of_a_damaged_movie_is_used(codec: Codec, capfd: pytest.CaptureFixture[str]):
    good = make_movie(
        shades(10), codec=codec, seconds=10, container_options={"movflags": "faststart"}
    )
    start = good.index(b"mdat")
    _, pictures = read(good[: start + (len(good) - start) // 2])
    found = [shown_image(picture) for picture in pictures]
    assert found == list(range(len(found)))
    assert 3 <= len(found) <= 7

    middle = start + (len(good) - start) // 2
    _, pictures = read(good[:middle] + b"\xff" * 400 + good[middle + 400 :])
    found = [shown_image(picture) for picture in pictures]
    assert 7 <= len(found) <= 10
    assert found == [picture.at_ms // 1000 for picture in pictures]
    assert capfd.readouterr() == ("", "")


def test_a_movie_that_claims_too_much_does_no_harm():
    good = make_movie(shades(10), seconds=10)
    place = good.index(b"stsz") + 8
    for count in (10**7, 2**31 - 1, 2**32 - 1):
        claim = (100).to_bytes(4) + count.to_bytes(4)
        assert why_skipped(good[:place] + claim + good[place + 8 :]) is SkipReason.DAMAGED
    # A table with ten million pictures of one byte, which all lie in the same place.
    many = 10**7
    endless = bytearray(good)
    for name, offset, numbers in (
        (b"stsz", 8, (1, many)),
        (b"stts", 12, (many,)),
        (b"stsc", 8, (1, 1, many, 1)),
    ):
        place = good.index(name) + offset
        endless[place : place + 4 * len(numbers)] = struct.pack(f">{len(numbers)}I", *numbers)
    assert why_skipped(bytes(endless)) is SkipReason.DAMAGED

    place = good.index(b"stts") + 12
    movie, pictures = read(good[:place] + (2**31 - 1).to_bytes(4) + good[place + 4 :])
    assert movie.length_ms < 2**31
    assert all(picture.at_ms < 2**31 for picture in pictures)


class SwitchedOff(io.BytesIO):
    """A NAS that is off after a while."""

    left = 0

    def read(self, size: int | None = -1, /) -> bytes:
        self.left -= 1
        if self.left < 0:
            raise OSError("The NAS is off")
        return super().read(size)


def test_a_movie_on_a_nas_that_is_off_is_not_damaged(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(movies, "PART", 1024)
    data = make_movie(shades(10), seconds=10)
    outcomes: set[str] = set()
    for reads in range(200):
        file = SwitchedOff(data)
        file.left = reads
        try:
            _, pictures = movies.read(file)
            assert len(list(pictures)) == 10
            outcomes.add("read")
            break
        except OSError as error:
            assert str(error) == "The NAS is off"
            outcomes.add("off")
    assert outcomes == {"off", "read"}


# Without rights

READ_APART = """
import hashlib, json, sys
from face import confined, movies
from face.photos import SkippedPhoto
confined.leave_no_trace()
confined.leave_others_alone()
confined.limit_memory(1)
movies.warm_up("Europe/Berlin")
confined.open_nothing_more()
def outcome(file):
    movie, pictures = movies.read(file, "Europe/Berlin")
    found = [(p.at_ms, hashlib.sha256(p.image.tobytes()).hexdigest()) for p in pictures]
    again = [(p.at_ms, hashlib.sha256(p.image.tobytes()).hexdigest())
             for p in movies.pictures_at(file, [at_ms for at_ms, _ in found])]
    assert again == found
    return [movie.width, movie.height, movie.length_ms, str(movie.taken_at), found]
try:
    result = outcome(sys.stdin.buffer)
except SkippedPhoto as skipped:
    result = skipped.reason
print(json.dumps(result))
"""


def read_apart(file: BinaryIO) -> object:
    result = subprocess.run(
        [sys.executable, "-I", "-c", READ_APART], stdin=file, capture_output=True, check=False
    )
    assert result.stderr == b""
    return json.loads(result.stdout)


@pytest.mark.parametrize(
    "options",
    [
        {"codec": "h264", "rotation": 90},
        {"codec": "h264", "key_distance": 60, "b_frames": 3, "with_sound": True},
        {"codec": "hevc", "hdr": "hlg"},
        {"codec": "hevc", "hdr": "pq", "key_distance": 60},
        {"codec": "mpeg4"},
    ],
)
def test_without_any_rights_movies_look_the_same(options: dict[str, Any], tmp_path: Path):
    metadata = {"creation_time": "2023-07-01T14:30:05Z"}
    path = tmp_path / "movie.mov"
    path.write_bytes(make_movie(shades(5), seconds=5, metadata=metadata, **options))
    try:
        movie, pictures = read(path.read_bytes(), "Europe/Berlin")
        expected: object = [
            movie.width,
            movie.height,
            movie.length_ms,
            "2023-07-01 16:30:05",
            [[p.at_ms, hashlib.sha256(p.image.tobytes()).hexdigest()] for p in pictures],
        ]
    except SkippedPhoto as skipped:
        expected = skipped.reason
    with path.open("rb") as file:
        assert read_apart(file) == expected


def test_only_movies_of_phones_are_movies():
    for name in ("a.mov", "b/IMG_1.MOV", "c.mp4", "d.m4v"):
        assert movies.is_movie(name)
    for name in ("a.jpg", "b.avi", "mov", "c.mov.txt"):
        assert not movies.is_movie(name)
