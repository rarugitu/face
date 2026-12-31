"""Made-up pictures with as much detail as photos, and copies of them. For tests of copies (A13)."""

import io
from pathlib import Path

import numpy as np
from PIL import Image, ImageCms, ImageDraw, ImageFont

LANCZOS = Image.Resampling.LANCZOS
WIDTH, HEIGHT = 2000, 1500
ASTRONAUT = Path(__file__).parent / "fixtures" / "astronaut.jpg"


def noise(random: np.random.Generator, *layers: tuple[int, float]) -> np.ndarray:
    """Spots of several sizes, each with a strength."""
    total = np.zeros((HEIGHT, WIDTH, 3), np.float32)
    for size, strength in layers:
        spots = random.normal(0, strength, (HEIGHT // size, WIDTH // size, 3)).astype(np.float32)
        for band in range(3):
            large = Image.fromarray(spots[..., band]).resize((WIDTH, HEIGHT), 3)
            total[..., band] += np.asarray(large)
    return total


def picture_of(values: np.ndarray) -> Image.Image:
    return Image.fromarray(np.rint(values).clip(0, 255).astype(np.uint8))


def landscape(number: int = 1) -> Image.Image:
    random = np.random.default_rng(number)
    sky = np.linspace(210, 90, HEIGHT)[:, None, None] * np.array([0.8, 0.95, 1.1])
    return picture_of(sky + noise(random, (460, 25), (100, 14), (20, 9), (4, 8)))


def portrait() -> Image.Image:
    with Image.open(ASTRONAUT) as image:
        return image.convert("RGB").resize((HEIGHT, HEIGHT), LANCZOS)


def snow() -> Image.Image:
    return picture_of(232 + noise(np.random.default_rng(1), (600, 7), (130, 3), (5, 2)))


def night() -> Image.Image:
    return picture_of(12 + noise(np.random.default_rng(1), (600, 5), (5, 4)))


def another_shot(image: Image.Image, number: int = 7) -> Image.Image:
    """The noise of a camera, which is different each time."""
    values = np.asarray(image).astype(np.float32)
    return picture_of(values + np.random.default_rng(number).normal(0, 3, values.shape))


def moved(image: Image.Image, pixels: float) -> Image.Image:
    way = (1, 0, pixels, 0, 1, pixels / 2)
    return image.transform(image.size, Image.Transform.AFFINE, way, Image.Resampling.BICUBIC)


def cropped(image: Image.Image, part: float) -> Image.Image:
    x, y = int(image.width * part / 2), int(image.height * part / 2)
    inside = image.crop((x, y, image.width - x, image.height - y))
    return inside.resize(image.size, LANCZOS)


def with_date(image: Image.Image) -> Image.Image:
    dated = image.copy()
    font = ImageFont.load_default(40)
    place = (image.width - 280, image.height - 60)
    ImageDraw.Draw(dated).text(place, "14.07.2023", fill=(250, 150, 40), font=font)
    return dated


def smaller(image: Image.Image, long_side: int) -> Image.Image:
    scale = long_side / max(image.size)
    return image.resize((round(image.width * scale), round(image.height * scale)), LANCZOS)


def save(
    image: Image.Image,
    kind: str = "JPEG",
    quality: int = 90,
    profile: bytes | None = None,
    exif: Image.Exif | None = None,
) -> bytes:
    file = io.BytesIO()
    more = {"exif": exif.tobytes()} if exif is not None else {}
    image.save(file, kind, quality=quality, icc_profile=profile, **more)
    return file.getvalue()


def wide_colours() -> bytes:
    """A small colour profile like the one of an iPhone, with the colours of Display P3."""

    def fixed(*values: float) -> bytes:
        return b"".join(round(value * 65536).to_bytes(4, "big", signed=True) for value in values)

    white = fixed(0.9642, 1, 0.8249)
    tags = {
        b"desc": b"desc" + bytes(4) + (2).to_bytes(4, "big") + b"P\0" + bytes(79),
        b"wtpt": b"XYZ " + bytes(4) + white,
        b"rXYZ": b"XYZ " + bytes(4) + fixed(0.51512, 0.2412, -0.00105),
        b"gXYZ": b"XYZ " + bytes(4) + fixed(0.29198, 0.69225, 0.04189),
        b"bXYZ": b"XYZ " + bytes(4) + fixed(0.1571, 0.06657, 0.78407),
        **{
            name: b"curv" + bytes(4) + b"\0\0\0\1\2\x33\0\0" for name in (b"rTRC", b"gTRC", b"bTRC")
        },
    }
    start = 128 + 4 + 12 * len(tags)
    table, data = len(tags).to_bytes(4, "big"), b""
    for name, value in tags.items():
        table += name + (start + len(data)).to_bytes(4, "big") + len(value).to_bytes(4, "big")
        data += value + bytes(-len(value) % 4)
    size = 128 + len(table) + len(data)
    head = size.to_bytes(4, "big") + b"none" + b"\2\x10\0\0" + b"mntrRGB XYZ " + bytes(12) + b"acsp"
    head += bytes(28) + white
    return head + bytes(128 - len(head)) + table + data


def converted(image: Image.Image, before: bytes) -> Image.Image:
    """What programs make of a photo from an iPhone: the same colours, written in the usual way."""
    usual = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB"))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    result = ImageCms.profileToProfile(image, ImageCms.ImageCmsProfile(io.BytesIO(before)), usual)
    assert result
    return result
