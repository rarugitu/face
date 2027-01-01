"""Makes movies like those of phones, for the tests.

The FFmpeg in the image cannot do this. Only the ready-made PyAV that developers use has encoders.
"""

import struct
import tempfile
from collections.abc import Iterable, Mapping
from fractions import Fraction
from typing import Literal

import av
import numpy as np
from av.dictionary import OptionValue
from av.video.frame import VideoFrame
from av.video.reformatter import ColorPrimaries, ColorRange, Colorspace, ColorTrc
from av.video.stream import VideoStream
from numpy.typing import NDArray
from PIL import Image

type Hdr = Literal["hlg", "pq"]
type Matrix = tuple[int, int, int, int]  # where the x and the y of each corner go

# How phones store that a movie has to be turned to the right before showing it.
ROTATIONS: dict[int, Matrix] = {
    0: (1, 0, 0, 1),
    90: (0, 1, -1, 0),
    180: (-1, 0, 0, -1),
    270: (0, -1, 1, 0),
}
MIRRORED: Matrix = (-1, 0, 0, 1)

WHITE = 203  # the brightness of normal white in HDR, in candela per square metre
TO_BT2020 = np.array([[0.6274, 0.3293, 0.0433], [0.0691, 0.9195, 0.0114], [0.0164, 0.088, 0.8956]])
BRIGHTNESS = np.array([0.2627, 0.678, 0.0593])  # of red, green and blue, in BT.2020


def make_movie(
    images: Iterable[Image.Image],
    *,
    codec: Literal["h264", "hevc", "mpeg4"] = "h264",
    size: tuple[int, int] | None = None,  # as stored, before turning. The first image has it too.
    seconds: float | None = None,  # the images are spread evenly over it, and each is held
    times: Iterable[float] | None = None,  # of each image, instead of an even distance
    fps: int = 30,
    key_distance: float = 1.0,  # seconds
    b_frames: int = 0,
    open_gop: bool = False,
    rotation: int = 0,  # degrees to the right
    matrix: Matrix | None = None,  # instead of a rotation
    pixel_shape: Fraction = Fraction(1),
    metadata: Mapping[str, str] | None = None,
    hdr: Hdr | None = None,
    colours: Colorspace | None = Colorspace.ITU709,  # with None, the movie does not say it
    full_range: bool = False,
    container_options: Mapping[str, str] | None = None,
    with_sound: bool = False,
    crf: int = 18,
) -> bytes:
    """A MOV file.

    Without `times`, there are `fps` pictures each second. Every image is shown equally long, so a
    movie of 10 seconds from 10 images changes once a second.
    """
    pictures = list(images)
    width, height = size or pictures[0].size
    moments = make_moments(len(pictures), seconds, times, fps)
    options = {"movflags": "use_metadata_tags", **(container_options or {})}
    # FFmpeg opens the file a second time when it has to move the table to the start.
    with (
        tempfile.NamedTemporaryFile(suffix=".mov") as file,
        av.open(file.name, "w", options=options) as container,
    ):
        container.metadata.update(metadata or {})
        name = {"h264": "libx264", "hevc": "libx265", "mpeg4": "mpeg4"}[codec]
        stream = container.add_stream(name, rate=fps)
        assert isinstance(stream, VideoStream)
        context = stream.codec_context
        context.width, context.height = width, height
        context.pix_fmt = "yuv420p10le" if hdr else "yuv420p"
        context.time_base = stream.time_base = Fraction(1, 600)  # what iPhones use
        context.sample_aspect_ratio = pixel_shape
        if hdr:
            context.colorspace = 9  # BT.2020
            context.color_primaries = ColorPrimaries.BT2020
            context.color_trc = ColorTrc.ARIB_STD_B67 if hdr == "hlg" else ColorTrc.SMPTE2084
        elif colours is not None:
            context.colorspace = 1 if colours == Colorspace.ITU709 else 6
        if hdr or colours is not None or full_range:
            context.color_range = ColorRange.JPEG if full_range else ColorRange.MPEG
        distance = max(1, round(key_distance * fps))
        context.options = encoder_options(codec, distance, b_frames, open_gop, crf)
        if codec == "hevc":
            context.codec_tag = "hvc1"  # the only kind that Apple's programs play
        turned = matrix or ROTATIONS[rotation]
        if turned != ROTATIONS[0]:
            a, b, c, d = (part * 0x10000 for part in turned)
            stream.set_display_matrix((a, b, 0, c, d, 0, 0, 0, 1 << 30))
        sound = container.add_stream("aac", rate=48000) if with_sound else None

        shown = None
        frame = VideoFrame()
        for number, moment in moments:
            if number != shown:
                image = pictures[number].convert("RGB").resize((width, height))
                frame = to_frame(image, hdr, colours, full_range)
                shown = number
            frame.pts = round(moment * 600)
            frame.time_base = Fraction(1, 600)
            container.mux(stream.encode(frame))
        container.mux(stream.encode(None))
        if sound:
            samples = np.zeros((1, 1024), np.float32)
            for start in range(0, round(moments[-1][1] * 48000), 1024):
                silence = av.AudioFrame.from_ndarray(samples, format="fltp", layout="mono")
                silence.sample_rate = 48000
                silence.pts = start
                container.mux(sound.encode(silence))
            container.mux(sound.encode(None))
        container.close()
        return file.read()


def make_moments(
    images: int, seconds: float | None, times: Iterable[float] | None, fps: int
) -> list[tuple[int, float]]:
    """Which image to show, and when."""
    if times is not None:
        return list(zip(range(images), times, strict=True))
    count = round(seconds * fps) if seconds is not None else images
    return [(number * images // count, number / fps) for number in range(count)]


def encoder_options(
    codec: str, distance: int, b_frames: int, open_gop: bool, crf: int
) -> dict[str, OptionValue]:
    """Key pictures only where they are asked for."""
    if codec == "mpeg4":
        return {"g": str(distance)}
    settings = f"keyint={distance}:min-keyint={distance}:scenecut=0:bframes={b_frames}"
    settings += f":open-gop={int(open_gop)}"
    if codec == "hevc":
        settings += ":log-level=none:pools=2:frame-threads=1"
    return {
        "preset": "ultrafast",
        "crf": str(crf),
        f"x26{4 if codec == 'h264' else 5}-params": settings,
    }


def to_frame(
    image: Image.Image, hdr: Hdr | None, colours: Colorspace | None, full_range: bool
) -> VideoFrame:
    if hdr:
        return to_hdr_frame(image, hdr)
    return VideoFrame.from_image(image).reformat(
        format="yuv420p",
        dst_colorspace=colours or Colorspace.ITU709,
        dst_color_range=ColorRange.JPEG if full_range else ColorRange.MPEG,
    )


def to_hdr_frame(image: Image.Image, hdr: Hdr) -> VideoFrame:
    """Calculated here from the standards, so that it does not rely on what it is meant to test."""
    signal = np.asarray(image, np.float64) / 255
    linear = np.where(signal <= 0.04045, signal / 12.92, ((signal + 0.055) / 1.055) ** 2.4)
    light = np.clip(linear @ TO_BT2020.T, 0, 1) * WHITE
    stored = to_pq(light) if hdr == "pq" else to_hlg(light)
    y = stored @ BRIGHTNESS
    blue = (stored[..., 2] - y) / 1.8814
    red = (stored[..., 0] - y) / 1.4746
    frame = VideoFrame(image.width, image.height, "yuv420p10le")
    planes = (64 + 876 * y, 512 + 896 * blue[::2, ::2], 512 + 896 * red[::2, ::2])
    for plane, values in zip(frame.planes, planes, strict=True):
        rows = np.zeros((plane.height, plane.line_size // 2), "<u2")
        rows[:, : values.shape[1]] = np.round(values)
        plane.update(rows.tobytes())
    frame.colorspace = 9
    frame.color_range = ColorRange.MPEG
    frame.color_primaries = ColorPrimaries.BT2020
    frame.color_trc = ColorTrc.ARIB_STD_B67 if hdr == "hlg" else ColorTrc.SMPTE2084
    return frame


def to_pq(light: NDArray[np.float64]) -> NDArray[np.float64]:
    """SMPTE ST 2084."""
    part = (light / 10000) ** 0.1593017578125
    return ((0.8359375 + 18.8515625 * part) / (1 + 18.6875 * part)) ** 78.84375


def to_hlg(light: NDArray[np.float64]) -> NDArray[np.float64]:
    """ARIB STD-B67, for a screen of 1000 candela, as in ITU-R BT.2100."""
    shown = light / 1000
    scene = shown * np.maximum(shown @ BRIGHTNESS, 1e-9)[..., None] ** (1 / 1.2 - 1)
    bright = 0.17883277 * np.log(np.maximum(12 * scene - 0.28466892, 1e-9)) + 0.55991073
    return np.where(scene <= 1 / 12, np.sqrt(3 * scene), bright)


def cut(movie: bytes, start: float, seconds: float) -> bytes:
    """As phones cut a movie: everything stays in the file, and a list says what to show."""
    place = movie.index(b"elst")
    clock = movie.index(b"mdhd") + 16
    (units,) = struct.unpack(">I", movie[clock : clock + 4])
    (first,) = struct.unpack(">i", movie[place + 16 : place + 20])
    entry = struct.pack(">Ii", round(seconds * 1000), first + round(start * units))
    return movie[: place + 12] + entry + movie[place + 20 :]
