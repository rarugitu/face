// @vitest-environment node
import { readFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { expect, test } from "vitest";
import { type Outline, type Outlines, type Packed, unpack } from "./outlines";

const read = (name: string) =>
  unpack(
    JSON.parse(
      gunzipSync(
        readFileSync(new URL(`./${name}.bin`, import.meta.url)),
      ).toString(),
    ) as Packed,
  );
const maps: Record<string, Outlines> = {
  far: read("far"),
  near: read("near"),
};

/** The same calculation as on the server. */
const place = (latitude: number, longitude: number) => ({
  x: longitude / 360 + 0.5,
  y:
    0.5 -
    Math.log(Math.tan(((45 + latitude / 2) * Math.PI) / 180)) / 2 / Math.PI,
});

function crosses(line: Outline, x: number, y: number) {
  let count = 0;
  const { points } = line;
  for (let i = 0; i < points.length; i += 2) {
    const at = (index: number) => points[index % points.length] ?? 0;
    const [ax, ay, bx, by] = [at(i), at(i + 1), at(i + 2), at(i + 3)];
    if (ay > y !== by > y && x < ((bx - ax) * (y - ay)) / (by - ay) + ax)
      count++;
  }
  return count;
}

/** Edges can go on past the date line, so the place is looked for on each side. */
const isIn = (lines: Outline[], x: number, y: number) =>
  [-1, 0, 1].some(
    (turn) =>
      lines.reduce((sum, line) => sum + crosses(line, x + turn, y), 0) % 2 ===
      1,
  );
const isLand = ({ land, lakes }: Outlines, x: number, y: number) =>
  isIn(land, x, y) && !isIn(lakes, x, y);

test.each(["far", "near"])("land and sea are where they belong: %s", (name) => {
  const map = maps[name] as Outlines;
  const on = (latitude: number, longitude: number) => {
    const { x, y } = place(latitude, longitude);
    return isLand(map, x, y);
  };
  for (const [latitude, longitude] of [
    [50.06, 19.94], // Kraków
    [-33.9, 150.8], // west of Sydney
    [67, 179.5], // Russia, on both sides of the date line
    [67, -179.5],
    [-80, 0], // Antarctica
    [-75, 100],
    [45.7, -82.2], // Manitoulin, an island in a lake
  ] as const)
    expect(on(latitude, longitude), String(latitude)).toBe(true);
  for (const [latitude, longitude] of [
    [0, 0],
    [55.6, 18.5], // the Baltic Sea
    [42, 51], // the Caspian Sea
    [0, 179.99],
    [61, 31.5], // Lake Ladoga
    [-1, 33], // Lake Victoria
    [46.45, 6.55], // Lake Geneva
    [-60, -150],
  ] as const)
    expect(on(latitude, longitude), String(latitude)).toBe(false);
});

test("borders follow the countries of the place names", () => {
  for (const { borders } of Object.values(maps)) {
    const isNear = (latitude: number, longitude: number, degrees: number) => {
      const at = place(latitude, longitude);
      return borders.some(({ points }) => {
        for (let i = 0; i < points.length; i += 2)
          if (
            Math.hypot((points[i] ?? 0) - at.x, (points[i + 1] ?? 0) - at.y) <
            degrees / 360
          )
            return true;
        return false;
      });
    };
    expect(isNear(49.2, 20.1, 0.3)).toBe(true); // Poland and Slovakia
    expect(isNear(42.7, 21.2, 0.8)).toBe(true); // around Kosovo
    expect(isNear(46.1, 33.7, 0.5)).toBe(false); // between Crimea and the rest of Ukraine
    expect(isNear(35.15, 33.4, 0.5)).toBe(false); // through Cyprus
  }
});

test("every country has one name, inside of it", () => {
  const { names } = maps.far as Outlines;
  const codes = names.map(({ code }) => code);
  expect(codes).toEqual(expect.arrayContaining(["PL", "PT", "US", "XK"]));
  for (const code of codes) expect(code).toMatch(/^[A-Z]{2}$/);
  const large = names.filter(({ room }) => room > 0.005);
  expect(large.length).toBeGreaterThan(50);
  for (const { code, x, y } of large)
    expect(isLand(maps.far as Outlines, x, y), code).toBe(true);
});
