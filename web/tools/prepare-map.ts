/**
 * For developers: makes the two files of the world map in src/map/ from Natural Earth, which is in
 * the public domain. They are in the repo, so building the app needs nothing from here. To renew
 * them, download the package world-atlas, and the lakes, which are not in it. Then pass both folders:
 *
 *     npm pack world-atlas@2.0.2 && tar -xzf world-atlas-2.0.2.tgz
 *     lakes=https://raw.githubusercontent.com/nvkelso/natural-earth-vector/v5.1.2/geojson
 *     curl --create-dirs --output-dir lakes --remote-name-all $lakes/ne_{50,10}m_lakes.geojson
 *     node tools/prepare-map.ts package lakes
 *
 * Then change the versions in src/map/LICENCE.txt.
 */
import { readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { gzipSync } from "node:zlib";

type Point = [x: number, y: number];
type Arcs = number[][][] | number[][];

interface Country {
  type: "Polygon" | "MultiPolygon";
  /** The number of the country in ISO 3166. */
  id?: string;
  properties: { name: string };
  arcs: Arcs;
}

/** What world-atlas holds. Each line, or arc, is in it once, and countries refer to it. */
interface Atlas {
  transform: { scale: Point; translate: Point };
  arcs: Point[][];
  objects: {
    countries: { geometries: Country[] };
    land: { geometries: Country[] };
  };
}

/** GeoJSON. The first ring of each polygon is the shore, and the others are islands. */
interface Lakes {
  features: {
    geometry:
      | { type: "Polygon"; coordinates: Point[][] }
      | { type: "MultiPolygon"; coordinates: Point[][][] };
  }[];
}

/** The steps of the numbers in the file: the whole world is this wide and high. */
const STEPS = { far: 2 ** 15, near: 2 ** 17 };
/** How far a line may move when points are left out, in the same steps. */
const TOLERANCE = 0.9;

/** The same as in world_map.py: the world as a square, from 0 to 1. */
const LAST_LATITUDE = 85.0511287798066;
function project([longitude, latitude]: Point): Point {
  const limited = Math.min(Math.max(latitude, -LAST_LATITUDE), LAST_LATITUDE);
  const angle = Math.PI / 4 + (limited * Math.PI) / 360;
  return [
    longitude / 360 + 0.5,
    0.5 - Math.log(Math.tan(angle)) / (2 * Math.PI),
  ];
}

/**
 * The map shows the same countries as the place names from GeoNames. Natural Earth draws more of
 * them, such as military bases, and those have no number.
 */
const CODES: Record<string, string> = {
  Kosovo: "XK",
  Somaliland: "SO",
  "N. Cyprus": "CY",
  "Cyprus U.N. Buffer Zone": "CY",
  Akrotiri: "CY",
  Dhekelia: "CY",
  Baikonur: "KZ",
  "USNB Guantanamo Bay": "CU",
};
function codeOf(country: Country): string | undefined {
  const { id, properties } = country;
  if (!id) return CODES[properties.name];
  return new Intl.Locale(`und-${id}`).region;
}

/** An arc that is used backwards has the number ~n. */
const index = (arc: number) => (arc < 0 ? ~arc : arc);
const ringsOf = ({ type, arcs }: Country) =>
  type === "Polygon" ? (arcs as number[][]) : (arcs as number[][][]).flat();

/** Leaves out points that are close to the line between their neighbours (Douglas and Peucker). */
function simplify(points: Point[], tolerance: number): Point[] {
  const keep = new Set([0, points.length - 1]);
  const parts: [number, number][] = [[0, points.length - 1]];
  for (let part = parts.pop(); part; part = parts.pop()) {
    const [first, last] = part;
    const [from, to] = [points[first], points[last]];
    let farthest = 0;
    let at = -1;
    for (let i = first + 1; i < last; i++) {
      const point = points[i];
      const away = distanceToLine(point, from, to);
      if (away > farthest) [farthest, at] = [away, i];
    }
    if (farthest <= tolerance) continue;
    keep.add(at);
    parts.push([first, at], [at, last]);
  }
  return points.filter((_, i) => keep.has(i));
}

function distanceToLine([x, y]: Point, [ax, ay]: Point, [bx, by]: Point) {
  const [dx, dy] = [bx - ax, by - ay];
  const length = dx * dx + dy * dy;
  const along = length
    ? Math.min(1, Math.max(0, ((x - ax) * dx + (y - ay) * dy) / length))
    : 0;
  return Math.hypot(x - ax - along * dx, y - ay - along * dy);
}

/** Goes on across the date line, instead of jumping to the other side of the world. */
function unwrap(points: Point[]): Point[] {
  let turns = 0;
  return points.map(([x, y], i) => {
    const before = points[i - 1]?.[0] ?? x;
    if (x - before > 0.5) turns--;
    if (x - before < -0.5) turns++;
    return [x + turns, y];
  });
}

/** Whole numbers, each as the difference from the point before. */
function pack(points: Point[], steps: number): number[] {
  const packed: number[] = [];
  let [lastX, lastY] = [0, 0];
  for (const [i, point] of points.entries()) {
    const [x, y] = [Math.round(point[0] * steps), Math.round(point[1] * steps)];
    if (i > 0 && x === lastX && y === lastY) continue;
    packed.push(x - lastX, y - lastY);
    [lastX, lastY] = [x, y];
  }
  return packed;
}

const areaOf = (ring: Point[]) =>
  Math.abs(
    ring.reduce((sum, [x, y], i) => {
      const [nextX, nextY] = ring[(i + 1) % ring.length];
      return sum + x * nextY - nextX * y;
    }, 0) / 2,
  );

function isInside([x, y]: Point, rings: Point[][]) {
  let inside = false;
  for (const ring of rings)
    for (const [i, [ax, ay]] of ring.entries()) {
      const [bx, by] = ring[(i + 1) % ring.length];
      if (ay > y !== by > y && x < ((bx - ax) * (y - ay)) / (by - ay) + ax)
        inside = !inside;
    }
  return inside;
}

/** Where the name fits best: the point of the largest part that is farthest from its edges. */
function placeName(rings: Point[][]): { x: number; y: number; room: number } {
  const [main] = rings.toSorted((a, b) => areaOf(b) - areaOf(a));
  const xs = main.map(([x]) => x);
  const ys = main.map(([, y]) => y);
  let [left, right] = [Math.min(...xs), Math.max(...xs)];
  let [top, bottom] = [Math.min(...ys), Math.max(...ys)];
  let best = { x: (left + right) / 2, y: (top + bottom) / 2, room: 0 };
  for (let round = 0; round < 4; round++) {
    const [stepX, stepY] = [(right - left) / 20, (bottom - top) / 20];
    for (let i = 0; i <= 20; i++)
      for (let j = 0; j <= 20; j++) {
        const point: Point = [left + i * stepX, top + j * stepY];
        // Not in another part, and not in another country inside of this one.
        if (!isInside(point, [main]) || !isInside(point, rings)) continue;
        // Names are wide and not high, so room to the sides counts more.
        const flatten = ([x, y]: Point): Point => [x, y * 2];
        const room = main.reduce((least, from, k) => {
          const to = main[(k + 1) % main.length];
          return Math.min(
            least,
            distanceToLine(flatten(point), flatten(from), flatten(to)),
          );
        }, Infinity);
        if (room > best.room) best = { x: point[0], y: point[1], room };
      }
    [left, right] = [best.x - stepX, best.x + stepX];
    [top, bottom] = [best.y - stepY, best.y + stepY];
  }
  return best;
}

/** Like the land, but each ring stands for itself. */
function prepareLakes({ features }: Lakes, steps: number) {
  return features
    .flatMap(({ geometry }) =>
      geometry.type === "Polygon"
        ? geometry.coordinates
        : geometry.coordinates.flat(),
    )
    .map((ring) => ring.map(([x, y]) => project([x, y])))
    .map((ring) => pack(simplifyRing(ring, TOLERANCE / steps), steps))
    .filter((points) => points.length >= 6)
    .sort((a, b) => b.length - a.length);
}

/** Its two ends are the same point, so there is no line between them. It is cut in two halves. */
function simplifyRing(ring: Point[], tolerance: number): Point[] {
  const middle = Math.floor(ring.length / 2);
  return [
    ...simplify(ring.slice(0, middle + 1), tolerance).slice(0, -1),
    ...simplify(ring.slice(middle), tolerance).slice(0, -1),
  ];
}

function prepare(atlas: Atlas, steps: number, withNames: boolean) {
  const { scale, translate } = atlas.transform;
  const arcs = atlas.arcs.map((arc) => {
    let [x, y] = [0, 0];
    const points = arc.map(([dx, dy]) => {
      [x, y] = [x + dx, y + dy];
      return project([
        x * scale[0] + translate[0],
        y * scale[1] + translate[1],
      ]);
    });
    return simplify(unwrap(points), TOLERANCE / steps);
  });
  const ring = (numbers: number[]) =>
    unwrap(
      numbers.flatMap((number) => {
        const arc = arcs[index(number)];
        // Each arc starts where the last one ended.
        return (number < 0 ? arc.toReversed() : arc).slice(0, -1);
      }),
    );

  const land = atlas.objects.land.geometries
    .flatMap(ringsOf)
    .map(ring)
    .map((points) => {
      const [first, last] = [points[0], points[points.length - 1]];
      if (Math.abs(last[0] - first[0]) < 0.5) return points;
      // Antarctica goes around the pole. The map ends before that.
      return [
        ...points,
        [first[0] + Math.sign(last[0] - first[0]), first[1]] as Point,
        [first[0] + Math.sign(last[0] - first[0]), 1] as Point,
        [first[0], 1] as Point,
      ];
    })
    .map((points) => pack(points, steps))
    .filter((points) => points.length >= 6)
    .sort((a, b) => b.length - a.length);

  const users = new Map<number, Set<string>>();
  for (const country of atlas.objects.countries.geometries)
    for (const arc of ringsOf(country).flat().map(index)) {
      const names = users.get(arc) ?? new Set();
      names.add(codeOf(country) ?? country.properties.name);
      users.set(arc, names);
    }
  const borders = [...users]
    .filter(([arc, names]) => names.size > 1 && !isInUkraine(arc, names))
    .map(([arc]) => pack(arcs[arc], steps));

  /** GeoNames lists the towns in Crimea under Ukraine, and Natural Earth draws a border there. */
  function isInUkraine(arc: number, names: Set<string>) {
    if (!names.has("UA") || !names.has("RU")) return false;
    const [x, y] = arcs[arc][0];
    const [east, north] = project([35.5, 46.5]);
    return x < east && y > north;
  }

  const names = atlas.objects.countries.geometries.flatMap((country) => {
    const code = codeOf(country);
    if (!withNames || !code || (!country.id && code !== "XK")) return [];
    const { x, y, room } = placeName(ringsOf(country).map(ring));
    const rounded = [x, y, room].map((value) => Number(value.toFixed(5)));
    return [[code, ...rounded] as [string, number, number, number]];
  });
  return { steps, land, borders, names };
}

const [, , folder, lakesFolder] = process.argv;
if (!folder || !lakesFolder)
  throw new Error("Pass the folders of the package world-atlas and the lakes");
const read = (...path: [string, string]) =>
  JSON.parse(readFileSync(join(...path), "utf8")) as unknown;
for (const [name, detail] of [
  ["far", "50m"],
  ["near", "10m"],
] as const) {
  const atlas = read(folder, `countries-${detail}.json`) as Atlas;
  const lakes = read(lakesFolder, `ne_${detail}_lakes.geojson`) as Lakes;
  // The names would be the same in both.
  const map = {
    ...prepare(atlas, STEPS[name], name === "far"),
    lakes: prepareLakes(lakes, STEPS[name]),
  };
  const packed = gzipSync(JSON.stringify(map), { level: 9 });
  writeFileSync(new URL(`../src/map/${name}.bin`, import.meta.url), packed);
  const points = [...map.land, ...map.lakes, ...map.borders].flat().length / 2;
  console.log(
    `${name}: ${String(points)} points, ${String(packed.length)} bytes`,
  );
}
