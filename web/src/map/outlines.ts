/** The outlines of the world, which are a part of the app. See LICENCE.txt and tools/prepare-map.ts. */
import farAddress from "./far.bin?url";
import nearAddress from "./near.bin?url";

/** A line or the edge of some land, in fractions of the map: x, y, x, y, and so on. */
export interface Outline {
  points: Float64Array;
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export interface CountryName {
  code: string;
  x: number;
  y: number;
  /** How far the name may reach before it leaves the country. */
  room: number;
}

export interface Outlines {
  land: Outline[];
  /** With their islands. */
  lakes: Outline[];
  borders: Outline[];
  names: CountryName[];
}

/** What is in the files. Each number is the difference from the point before. */
export interface Packed {
  steps: number;
  land: number[][];
  lakes: number[][];
  borders: number[][];
  names: [code: string, x: number, y: number, room: number][];
}

function unpackLine(packed: number[], steps: number): Outline {
  const points = new Float64Array(packed.length);
  const outline = {
    ...{ points, left: Infinity, top: Infinity },
    ...{ right: -Infinity, bottom: -Infinity },
  };
  let [x, y] = [0, 0];
  for (let i = 0; i < packed.length; i += 2) {
    x += (packed[i] ?? 0) / steps;
    y += (packed[i + 1] ?? 0) / steps;
    points[i] = x;
    points[i + 1] = y;
    outline.left = Math.min(outline.left, x);
    outline.right = Math.max(outline.right, x);
    outline.top = Math.min(outline.top, y);
    outline.bottom = Math.max(outline.bottom, y);
  }
  return outline;
}

export function unpack({
  steps,
  land,
  lakes,
  borders,
  names,
}: Packed): Outlines {
  const line = (packed: number[]) => unpackLine(packed, steps);
  return {
    land: land.map(line),
    lakes: lakes.map(line),
    borders: borders.map(line),
    names: names.map(([code, x, y, room]) => ({ code, x, y, room })),
  };
}

async function load(address: string): Promise<Outlines> {
  const response = await fetch(address);
  if (!response.ok || !response.body) throw new Error("No map");
  const text = response.body.pipeThrough(new DecompressionStream("gzip"));
  return unpack((await new Response(text).json()) as Packed);
}

/** For the whole world. It also has the names of the countries. */
export const loadFar = () => load(farAddress);
/** Five times as many points, only needed after zooming in. */
export const loadNear = () => load(nearAddress);
