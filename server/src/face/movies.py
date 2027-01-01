"""Reads movies from phones: when and where they were taken, and about one picture for each second.

Works on an open file, reads it in parts and never writes. Damaged movies are expected here, and
lead to a SkippedPhoto that says why, as in `photos.py`.
"""

import io
import math
import re
import struct
from bisect import bisect_right
from collections.abc import Generator, Iterator, Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import PurePath
from typing import BinaryIO, Final
from zoneinfo import ZoneInfo

import av
import av.logging
from av.container import InputContainer
from av.error import FFmpegError
from av.packet import Packet
from av.stream import Discard, Disposition
from av.video.frame import VideoFrame
from av.video.reformatter import ColorPrimaries, ColorRange, Colorspace, ColorTrc
from av.video.stream import VideoStream
from PIL import Image

from face.photos import SkippedPhoto, SkipReason

av.logging.set_level(None)  # its messages could describe the movie

MOVIE_ENDINGS = {".mov", ".mp4", ".m4v"}

# Only these decoders are used, whatever the file asks for. Every other one is a needless risk.
CODECS = ("h264", "hevc")
MAX_PIXELS = 36_000_000  # a little more than 8K
MAX_MS = 2**31 - 1  # more than three weeks, and the largest number in the database
PART = 128 * 1024  # bytes to read at once
THREADS = 3  # leaves one core of the Pi alone

# Seconds between two pictures. Key pictures are complete in themselves, so they are cheap.
USUAL = 0.95
CLOSEST = 0.5
FARTHEST = 1.5  # beyond that, the pictures between two key pictures are decoded as well

WIDEST_PIXEL = 4  # times its height, or the other way round. More than that is a mistake.

# How to turn a picture upright. The movie says where each corner goes: whether width and height
# change places, and whether the new x and the new y run backwards.
TURNS = {
    (False, True, False): Image.Transpose.FLIP_LEFT_RIGHT,
    (False, True, True): Image.Transpose.ROTATE_180,
    (False, False, True): Image.Transpose.FLIP_TOP_BOTTOM,
    (True, False, False): Image.Transpose.TRANSPOSE,
    (True, True, False): Image.Transpose.ROTATE_270,
    (True, True, True): Image.Transpose.TRANSVERSE,
    (True, False, True): Image.Transpose.ROTATE_90,
}
SIDEWAYS = {turn for (sideways, _, _), turn in TURNS.items() if sideways}

# What other movies start with, and at which byte.
OTHER_MOVIES = (
    (0, b"RIFF"),  # AVI
    (0, b"\x1a\x45\xdf\xa3"),  # MKV and WebM
    (0, b"\x00\x00\x01\xba"),  # MPG
    (0, b"\x00\x00\x01\xb3"),
    (0, b"\x30\x26\xb2\x75"),  # WMV
    (0, b"FLV"),
    (0, b"OggS"),
)

HDR = {ColorTrc.SMPTE2084, ColorTrc.ARIB_STD_B67}
WIDE_COLOURS = {ColorPrimaries.BT2020, ColorPrimaries.SMPTE431, ColorPrimaries.SMPTE432}
UNKNOWN_COLOURS = 2  # in the numbers that movies use for this
OLD_COLOURS_BELOW = 720  # lines, where a movie does not say how it stores colours


@dataclass(frozen=True)
class Movie:
    width: int  # of the upright picture
    height: int
    length_ms: int
    taken_at: datetime | None  # what the clock showed there, without a time zone
    coordinates: tuple[float, float] | None  # latitude and longitude


@dataclass(frozen=True)
class MoviePicture:
    at_ms: int
    image: Image.Image  # upright, in RGB, with the normal colours of a screen


@dataclass(frozen=True)
class Stretch:
    """A part of the movie that starts with a key picture, and how many pictures to take there.

    The times are those at which the decoder needs a picture. That is up to a few pictures before
    it is shown.
    """

    key: int
    start: int  # the first picture that is shown. A cut movie can start between key pictures.
    end: int
    pictures: int


def is_movie(path: str) -> bool:
    return PurePath(path).suffix.lower() in MOVIE_ENDINGS


def read(file: BinaryIO, time_zone: str | None = None) -> tuple[Movie, Iterator[MoviePicture]]:
    """What the movie is, and its pictures in order, about one for each second.

    `time_zone` is for the many phones that store only the time in UTC. Raises SkippedPhoto, also
    while going through the pictures if there is not a single good one.
    """
    reader = Reader(file)
    details = reader.container.metadata
    movie = Movie(
        *reader.upright_size,
        length_ms=reader.length_ms,
        taken_at=read_date(details, time_zone),
        coordinates=read_coordinates(details),
    )
    return movie, reader.all_pictures()


def pictures_at(file: BinaryIO, times: list[int]) -> Iterator[MoviePicture]:
    """The same pictures as `read` gave at these times, to make lost previews again."""
    return Reader(file).pictures_at(times)


def warm_up(time_zone: str | None = None) -> None:
    """Loads all that would otherwise be loaded when a movie first needs it.

    For processes that may not open any file, not even their own, once a movie has arrived.
    """
    if time_zone:
        ZoneInfo(time_zone)  # Python keeps it
    to_image(VideoFrame(16, 16, "yuv420p"), (16, 16))


class Source:
    """The file, for FFmpeg.

    When the NAS is off, that is not the movie's fault. FFmpeg would take it for the end of the
    file, so the error is kept here.
    """

    def __init__(self, file: BinaryIO) -> None:
        self.file = file
        self.error: OSError | None = None
        self.size = file.seek(0, io.SEEK_END)
        file.seek(0)

    def read(self, size: int = -1) -> bytes:
        try:
            return b"" if self.error else self.file.read(size)
        except OSError as error:
            self.error = error
            return b""

    def seek(self, offset: int, whence: int = 0) -> int:
        return self.file.seek(offset, whence)

    def tell(self) -> int:
        return self.file.tell()

    def check(self) -> None:
        if self.error:
            raise self.error


class Reader:
    def __init__(self, file: BinaryIO) -> None:
        self.source: Final = Source(file)
        start = self.source.read(12)
        self.source.seek(0)
        try:
            self.container: Final = open_container(self.source)
            self.stream: Final = find_stream(self.container)
            self.set_up()
        except (FFmpegError, SkippedPhoto) as error:
            self.source.check()
            if isinstance(error, SkippedPhoto):
                raise
            raise why_failed(start) from error
        self.source.check()

    def set_up(self) -> None:
        for stream in self.container.streams:
            if stream is not self.stream:
                stream.discard = Discard.all
        codec = self.stream.codec_context
        if codec.width <= 0 or codec.height <= 0:
            raise SkippedPhoto(SkipReason.DAMAGED)
        self.size = square_size(codec.width, codec.height, self.stream)
        if max(math.prod(self.size), codec.width * codec.height) > MAX_PIXELS:
            raise SkippedPhoto(SkipReason.TOO_LARGE)
        # Every picture takes some bytes. Going through a made-up table could take hours.
        if len(self.stream.index_entries) > self.source.size:
            raise SkippedPhoto(SkipReason.DAMAGED)
        self.turn = find_turn(codec.coded_side_data.get("display_matrix"))
        self.second = 1 / float(self.stream.time_base)  # in the units of the movie
        self.length = find_length(self.container, self.stream)
        self.load_parts()
        self.stretches = self.plan()
        between = any(stretch.pictures > 1 for stretch in self.stretches)
        codec.thread_count = THREADS
        # Several pictures at once only help where they follow each other.
        codec.thread_type = "AUTO" if between else "SLICE"
        # Pictures that no other one needs. There are enough without them.
        codec.skip_frame = "NONREF" if between else "DEFAULT"
        self.coming = self.packets()
        self.ahead: Packet[VideoStream] | None = None  # read already, but not needed yet
        self.delay = 0  # between decoding and showing a key picture

    @property
    def length_ms(self) -> int:
        return min(MAX_MS, round(self.length * 1000))

    @property
    def upright_size(self) -> tuple[int, int]:
        width, height = self.size
        return (height, width) if self.turn in SIDEWAYS else (width, height)

    def load_parts(self) -> None:
        """Some apps store a movie in many parts, each with a table of its own.

        Going through all of them once completes the table of the whole movie.
        """
        entries = self.stream.index_entries
        last = entries[-1].timestamp if len(entries) else 0
        length = (self.stream.duration or 0) or self.length * self.second
        if last < length - max(FARTHEST * self.second, length / 10):
            for _ in self.packets():
                pass

    def plan(self) -> list[Stretch]:
        """Which key pictures to take, and where to take pictures between them."""
        starts: list[tuple[int, int]] = []  # key picture, and first picture that is shown
        key: int | None = None
        end = 0
        for entry in self.stream.index_entries:
            if entry.is_keyframe:
                key = entry.timestamp
            if entry.is_discard:
                continue
            end = max(end, entry.timestamp)
            if key is not None:
                starts.append((key, entry.timestamp))
                key = None

        chosen: list[tuple[int, int]] = []
        for number, (key, start) in enumerate(starts):
            if chosen:
                before = chosen[-1][1]
                since = (start - before) / self.second
                is_last = number + 1 == len(starts)
                until_next = 0 if is_last else (starts[number + 1][1] - before) / self.second
                if since < CLOSEST or (since < USUAL and until_next <= FARTHEST):
                    continue
            chosen.append((key, start))

        stretches: list[Stretch] = []
        for number, (key, start) in enumerate(chosen):
            until = chosen[number + 1][0] if number + 1 < len(chosen) else end
            seconds = (until - start) / self.second
            pictures = max(2, round(seconds)) if seconds > FARTHEST else 1
            stretches.append(Stretch(key, start, until, pictures))
        return stretches

    def all_pictures(self) -> Generator[MoviePicture]:
        latest = -1
        with closing(self.container):
            for stretch in self.stretches:
                for at_ms, frame in self.frames_to_take(stretch):
                    if at_ms > latest:
                        latest = at_ms
                        yield self.picture(at_ms, frame)
        if latest < 0:
            raise SkippedPhoto(SkipReason.DAMAGED)

    def pictures_at(self, times: list[int]) -> Generator[MoviePicture]:
        starts = [stretch.start / self.second * 1000 for stretch in self.stretches]
        wanted: dict[int, set[int]] = {}
        for time in times:
            wanted.setdefault(max(0, bisect_right(starts, time) - 1), set()).add(time)
        with closing(self.container):
            for number, missing in sorted(wanted.items()):
                # The next stretch can start decoding a little before the last picture is shown.
                for stretch in reversed(self.stretches[max(0, number - 1) : number + 1]):
                    if missing:
                        yield from self.look_for(missing, stretch)

    def look_for(self, missing: set[int], stretch: Stretch) -> Generator[MoviePicture]:
        for at_ms, frame in self.frames_to_take(stretch):
            if at_ms in missing:
                missing.remove(at_ms)
                yield self.picture(at_ms, frame)
            if not missing:
                return

    def frames_to_take(self, stretch: Stretch) -> Generator[tuple[int, VideoFrame]]:
        """Pictures at even distances, with their times in milliseconds."""
        step = (stretch.end - stretch.start) / stretch.pictures
        taken = 0
        first: int | None = None
        with closing(self.decode(stretch)) as frames:
            for frame in frames:
                if frame.pts is None:
                    continue
                if first is None:
                    first = frame.pts
                if frame.pts < first + taken * step:
                    continue
                # Rounded up, so that a browser that jumps there shows this picture, and not the
                # one before.
                at_ms = math.ceil(frame.pts / self.second * 1000 - 0.001)
                yield min(MAX_MS, max(0, at_ms)), frame
                taken = max(taken + 1, math.floor((frame.pts - first) / step) + 1 if step else 1)
                if taken >= stretch.pictures:
                    return

    def decode(self, stretch: Stretch) -> Generator[VideoFrame]:
        """The good pictures from the key picture on, in the order they are shown."""
        codec = self.stream.codec_context
        packet = self.find(stretch.key)
        # Pictures that are shown before the key picture need others from before it.
        is_shown = stretch.start == stretch.key
        earliest = packet.pts if packet and is_shown else None
        # After damage, all pictures are wrong until the next key picture.
        damaged = False
        try:
            while packet:
                if packet.is_keyframe and damaged:
                    codec.flush_buffers()
                    damaged = False
                if not damaged:
                    frames = decode_packet(packet)
                    damaged = frames is None
                    for frame in frames or ():
                        if frame.is_corrupt:
                            damaged = True
                            break
                        if earliest is None or (frame.pts or 0) >= earliest:
                            yield frame
                packet = None if is_shown and stretch.pictures == 1 else self.next_packet()
                if packet and packet.is_keyframe and (packet.dts or 0) >= stretch.end:
                    self.ahead = packet
                    break
            if not damaged:
                for frame in decode_rest(self.stream):
                    if frame.is_corrupt:
                        break
                    if earliest is None or (frame.pts or 0) >= earliest:
                        yield frame
        finally:
            codec.flush_buffers()

    def find(self, key: int) -> Packet[VideoStream] | None:
        """The key picture that is decoded at this time."""
        packet, self.ahead = self.ahead, None
        if packet and packet.dts == key:
            return packet
        # FFmpeg looks for the time when a picture is shown, and the table has only the time when
        # it is decoded. The distance is the same nearly everywhere.
        time = key + self.delay
        for _ in range(4):
            try:
                self.container.seek(time, stream=self.stream)
            except FFmpegError as error:
                self.source.check()
                raise_if_no_memory(error)
                return None
            self.coming = self.packets()
            packet = self.next_packet()
            if packet is None or packet.dts is None:
                return None
            if packet.dts == key:
                self.delay = (packet.pts or key) - key
                return packet
            time += key - packet.dts
        return None

    def next_packet(self) -> Packet[VideoStream] | None:
        return next(self.coming, None)

    def packets(self) -> Generator[Packet[VideoStream]]:
        """Ends where the file does, or where it cannot be read."""
        try:
            for packet in self.container.demux(self.stream):
                self.source.check()
                if packet.size:  # the last one is empty
                    yield packet
        except FFmpegError as error:
            raise_if_no_memory(error)
        self.source.check()

    def picture(self, at_ms: int, frame: VideoFrame) -> MoviePicture:
        image = to_image(frame, self.size)
        return MoviePicture(at_ms, image if self.turn is None else image.transpose(self.turn))


def open_container(file: Source) -> InputContainer:
    return av.open(
        file,
        mode="r",
        format="mov",
        options={"max_pixels": str(MAX_PIXELS)},
        container_options={"codec_whitelist": ",".join(CODECS)},
        buffer_size=PART,
    )


def raise_if_no_memory(error: FFmpegError) -> None:
    if isinstance(error, MemoryError):
        raise error


def why_failed(start: bytes) -> SkippedPhoto:
    """Also when it took too much memory. That mostly comes from a made-up table, because no
    picture is needed yet. `confined.used_much_memory` tells when it does not."""
    is_other = any(start[place:].startswith(mark) for place, mark in OTHER_MOVIES)
    return SkippedPhoto(SkipReason.UNSUPPORTED if is_other else SkipReason.DAMAGED)


def find_stream(container: InputContainer) -> VideoStream:
    """The movie itself, and not a cover picture or a preview."""
    not_the_movie = Disposition.attached_pic | Disposition.timed_thumbnails
    if not len(container.streams):  # the file ends within its table
        raise SkippedPhoto(SkipReason.DAMAGED)
    streams = [s for s in container.streams.video if not s.disposition & not_the_movie]
    if not streams:
        raise SkippedPhoto(SkipReason.UNSUPPORTED)
    stream = max(streams, key=lambda stream: bool(stream.disposition & Disposition.default))
    # There is none if this FFmpeg has no decoder for it.
    if not stream.codec_context or stream.codec_context.name not in CODECS:
        raise SkippedPhoto(SkipReason.UNSUPPORTED)
    return stream


def find_length(container: InputContainer, stream: VideoStream) -> float:
    """In seconds."""
    if container.duration is not None:
        return max(0.0, container.duration / av.time_base)
    return max(0.0, float((stream.duration or 0) * stream.time_base))


def square_size(width: int, height: int, stream: VideoStream) -> tuple[int, int]:
    """The size with square pixels, not yet upright."""
    pixel = float(stream.sample_aspect_ratio or 1)
    if not 1 / WIDEST_PIXEL <= pixel <= WIDEST_PIXEL:
        return width, height
    if pixel >= 1:
        return round(width * pixel), height
    return width, round(height / pixel)


def find_turn(matrix: bytes | None) -> Image.Transpose | None:
    if matrix is None or len(matrix) < 36:
        return None
    a, b, _, c, d = struct.unpack("=5i", matrix[:20])
    sideways = abs(b) + abs(c) > abs(a) + abs(d)
    return TURNS.get((sideways, (c if sideways else a) < 0, (b if sideways else d) < 0))


def decode_packet(packet: Packet[VideoStream]) -> list[VideoFrame] | None:
    if packet.is_corrupt:  # such as where the file was cut off
        return None
    try:
        return packet.decode()
    except FFmpegError as error:
        raise_if_no_memory(error)
        return None


def decode_rest(stream: VideoStream) -> list[VideoFrame]:
    """The pictures that the decoder still holds back."""
    try:
        return stream.codec_context.decode(None)
    except FFmpegError as error:
        raise_if_no_memory(error)
        return []


def to_image(frame: VideoFrame, size: tuple[int, int]) -> Image.Image:
    """In the normal colours of a screen, also if the movie has brighter and stronger ones."""
    try:
        return convert(frame, size)
    except OSError:  # the movie names colours that do not exist
        frame.colorspace = frame.color_trc = frame.color_primaries = UNKNOWN_COLOURS
        frame.color_range = ColorRange.UNSPECIFIED
        return convert(frame, size)


def convert(frame: VideoFrame, size: tuple[int, int]) -> Image.Image:
    stored_as = None  # the picture says it
    if frame.colorspace == UNKNOWN_COLOURS:  # browsers guess the same
        is_old = min(frame.width, frame.height) < OLD_COLOURS_BELOW
        stored_as = Colorspace.ITU601 if is_old else Colorspace.ITU709
    is_hdr = frame.color_trc in HDR
    is_wide = is_hdr or frame.color_primaries in WIDE_COLOURS
    width, height = size
    return frame.to_image(
        width=width,
        height=height,
        src_colorspace=stored_as,
        dst_color_range=ColorRange.JPEG,  # from 0 to 255
        dst_color_trc=ColorTrc.IEC61966_2_1 if is_hdr else None,
        dst_color_primaries=ColorPrimaries.BT709 if is_wide else None,
        threads=THREADS,
    )


TIME = r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:\.\d+)?(?:Z|[+-]\d\d:?\d\d)?"


def read_date(details: Mapping[str, str], time_zone: str | None) -> datetime | None:
    """What the clock showed. iPhones store that, and most other phones only the time in UTC."""
    local = parse_time(details.get("com.apple.quicktime.creationdate"))
    if local and local.tzinfo not in (None, UTC):
        return local.replace(tzinfo=None)
    moment = local or parse_time(details.get("creation_time"))
    if moment is None:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    try:
        if zone := parse_zone(details.get("com.samsung.android.utc_offset")):
            return moment.astimezone(zone).replace(tzinfo=None)
        if time_zone:
            return moment.astimezone(ZoneInfo(time_zone)).replace(tzinfo=None)
    except OverflowError:  # at the end of the year 9999
        pass
    return None


def parse_time(value: str | None) -> datetime | None:
    """If a movie says it twice, FFmpeg gives both, with a semicolon between them."""
    parts = re.match(TIME, (value or "").strip(), re.ASCII)
    if not parts:
        return None
    try:
        moment = datetime.fromisoformat(parts[0])
    except ValueError:
        return None
    # Movies count from 1904 or 1970, and write that when they do not know.
    return moment if moment.year > 1970 else None


def parse_zone(value: str | None) -> tzinfo | None:
    """Such as +0200."""
    parts = re.fullmatch(r"([+-])(\d\d):?(\d\d)", (value or "").strip(), re.ASCII)
    if not parts:
        return None
    offset = timedelta(hours=int(parts[2]), minutes=int(parts[3]))
    if offset >= timedelta(days=1):
        return None
    return timezone(-offset if parts[1] == "-" else offset)


PLACE = re.compile(r"([+-]\d+(?:\.\d+)?)([+-]\d+(?:\.\d+)?)", re.ASCII)


def read_coordinates(details: Mapping[str, str]) -> tuple[float, float] | None:
    """Written as in ISO 6709, such as +52.2297+021.0122+113.000/."""
    for name in ("com.apple.quicktime.location.ISO6709", "location"):
        if not (parts := PLACE.match(details.get(name, "").strip())):
            continue
        latitude, longitude = to_degrees(parts[1]), to_degrees(parts[2])
        if abs(latitude) > 90 or abs(longitude) > 180:
            continue
        if latitude == longitude == 0:  # what phones write when they do not know
            continue
        return latitude, longitude
    return None


def to_degrees(value: str) -> float:
    """From degrees, or from degrees and minutes, or from degrees, minutes and seconds."""
    whole = len(value[1:].split(".")[0])
    number = abs(float(value))
    if whole >= 6:
        number = number // 10000 + number // 100 % 100 / 60 + number % 100 / 3600
    elif whole >= 4:
        number = number // 100 + number % 100 / 60
    return -number if value[0] == "-" else number
