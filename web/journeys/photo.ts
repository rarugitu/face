import { readFile } from "node:fs/promises";

// It holds one face, and neither a date nor coordinates.
const astronaut = new URL(
  "../../server/tests/fixtures/astronaut.jpg",
  import.meta.url,
);

const short = (value: number) => {
  const bytes = Buffer.alloc(2);
  bytes.writeUInt16BE(value);
  return bytes;
};
const long = (value: number) => {
  const bytes = Buffer.alloc(4);
  bytes.writeUInt32BE(value);
  return bytes;
};

const ASCII = 2;
const LONG = 4;
const FRACTION = 5;

/** One value in EXIF. `value` has four bytes: the value itself, or where to find it. */
const entry = (tag: number, type: number, count: number, value: Buffer) =>
  Buffer.concat([short(tag), short(type), long(count), value]);
const list = (...entries: Buffer[]) =>
  Buffer.concat([short(entries.length), ...entries, long(0)]);
/** Degrees, minutes and seconds, each as a fraction. */
const degrees = (value: number) =>
  Buffer.concat(
    [Math.round(Math.abs(value) * 10_000), 10_000, 0, 1, 0, 1].map(long),
  );

/** The bytes of a photo with one face. The date looks like 2023:07:01 12:30:00. */
export async function makePhoto(taken?: {
  date: string;
  latitude: number;
  longitude: number;
}): Promise<Buffer> {
  const photo = await readFile(astronaut);
  if (!taken) return photo;
  const { date, latitude, longitude } = taken;
  // Every part has a fixed size, so the places where they start are known.
  const exif = Buffer.concat([
    Buffer.from("MM\0*", "latin1"),
    long(8),
    list(entry(0x8769, LONG, 1, long(38)), entry(0x8825, LONG, 1, long(76))),
    list(entry(0x9003, ASCII, 20, long(56))), // at 38
    Buffer.from(`${date}\0`), // at 56
    // At 76. The coordinates themselves are at 130 and 154.
    list(
      entry(1, ASCII, 2, Buffer.from(latitude < 0 ? "S\0\0\0" : "N\0\0\0")),
      entry(2, FRACTION, 3, long(130)),
      entry(3, ASCII, 2, Buffer.from(longitude < 0 ? "W\0\0\0" : "E\0\0\0")),
      entry(4, FRACTION, 3, long(154)),
    ),
    degrees(latitude),
    degrees(longitude),
  ]);
  const content = Buffer.concat([Buffer.from("Exif\0\0"), exif]);
  return Buffer.concat([
    photo.subarray(0, 2),
    Buffer.from([0xff, 0xe1]),
    short(content.length + 2),
    content,
    photo.subarray(2),
  ]);
}
