import type { Point, Size } from "../parts/gestures";
import type { MapPart } from "../api";
import type { Outline, Outlines } from "./outlines";
import { isInBox, pointOf, type View, widthAt } from "./view";

export interface Colours {
  sea: string;
  land: string;
  border: string;
  text: string;
  font: string;
}

interface Box {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

const TEXT = 14; // pixels
const CIRCLE = 28; // from its middle to its edge
const DOT = 2.5;

/** Adds a line to the path, at every place where the map repeats itself. */
function trace(
  context: CanvasRenderingContext2D,
  outline: Outline,
  view: View,
  size: Size,
  isClosed: boolean,
) {
  const scale = widthAt(view.zoom);
  const top = view.y - size.height / 2 / scale;
  const half = size.width / 2 / scale;
  if (outline.bottom < top || outline.top > top + size.height / scale) return;
  const { points } = outline;
  const first = Math.ceil(view.x - half - outline.right);
  const last = Math.floor(view.x + half - outline.left);
  for (let turn = first; turn <= last; turn++) {
    const left = view.x - half - turn;
    let [beforeX, beforeY] = [Infinity, Infinity];
    for (let i = 0; i < points.length; i += 2) {
      const x = ((points[i] ?? 0) - left) * scale;
      const y = ((points[i + 1] ?? 0) - top) * scale;
      // Nobody can see steps that are smaller than a pixel.
      const isTiny = Math.abs(x - beforeX) < 0.7 && Math.abs(y - beforeY) < 0.7;
      if (isTiny && i < points.length - 2) continue;
      if (beforeX === Infinity) context.moveTo(x, y);
      else context.lineTo(x, y);
      [beforeX, beforeY] = [x, y];
    }
    if (isClosed) context.closePath();
  }
}

const overlap = (one: Box, other: Box) =>
  one.left < other.right &&
  one.right > other.left &&
  one.top < other.bottom &&
  one.bottom > other.top;

const boxAround = ({ x, y }: Point, width: number, height: number): Box => ({
  left: x - width / 2,
  right: x + width / 2,
  top: y - height / 2,
  bottom: y + height / 2,
});

/**
 * Draws the land, lakes, borders and names. The photos are on top of it as buttons. Names make room for
 * them and for each other, and the more important ones come first.
 */
export function drawMap(
  context: CanvasRenderingContext2D,
  view: View,
  size: Size,
  outlines: Outlines,
  names: Outlines["names"],
  part: MapPart | undefined,
  colours: Colours,
  nameOf: (country: string) => string,
) {
  context.fillStyle = colours.sea;
  context.fillRect(0, 0, size.width, size.height);

  context.beginPath();
  for (const land of outlines.land) trace(context, land, view, size, true);
  context.fillStyle = colours.land;
  context.fill("evenodd");

  context.beginPath();
  for (const lake of outlines.lakes) trace(context, lake, view, size, true);
  context.fillStyle = colours.sea;
  context.fill("evenodd");

  context.beginPath();
  for (const line of outlines.borders) trace(context, line, view, size, false);
  context.strokeStyle = colours.border;
  context.lineWidth = 1;
  context.lineJoin = "round";
  context.stroke();

  const taken = (part?.circles ?? []).map((circle) =>
    boxAround(pointOf(circle, view, size), 2 * CIRCLE, 2 * CIRCLE + 8),
  );
  context.textAlign = "center";
  context.textBaseline = "middle";
  context.lineWidth = 3;

  /** Writes a name at the first of these places that is free. */
  function write(name: string, width: number, places: Point[]) {
    const free = places.find((place) => {
      const box = boxAround(place, width + 6, TEXT + 6);
      const isInside = isInBox({ x: box.left, y: box.top }, size);
      if (!isInside || !isInBox({ x: box.right, y: box.bottom }, size))
        return false;
      return !taken.some((other) => overlap(box, other));
    });
    if (!free) return;
    taken.push(boxAround(free, width + 6, TEXT + 6));
    context.strokeStyle = colours.land; // around the letters, so that no border goes through
    context.strokeText(name, free.x, free.y);
    context.fillStyle = colours.text;
    context.fillText(name, free.x, free.y);
  }

  context.font = `600 ${String(TEXT)}px ${colours.font}`;
  const scale = widthAt(view.zoom);
  for (const country of names.toSorted((a, b) => b.room - a.room)) {
    const at = pointOf(country, view, size);
    if (!isInBox(at, size)) continue;
    const name = nameOf(country.code);
    const { width } = context.measureText(name);
    // Small ones are named once someone zooms in, even if the name is a little wider than they are.
    if (width > country.room * scale * 3) continue;
    const beside = CIRCLE + TEXT;
    write(name, width, [
      at,
      { x: at.x, y: at.y + beside },
      { x: at.x, y: at.y - beside },
    ]);
  }

  context.font = `${String(TEXT)}px ${colours.font}`;
  for (const town of part?.towns ?? []) {
    const at = pointOf(town, view, size);
    if (!isInBox(at, size)) continue;
    const { width } = context.measureText(town.name);
    const isUnderCircle = taken.some((box) =>
      overlap(box, boxAround(at, 1, 1)),
    );
    const down = isUnderCircle ? CIRCLE + TEXT : TEXT;
    const before = taken.length;
    write(town.name, width, [
      { x: at.x, y: at.y + down },
      { x: at.x, y: at.y - down },
    ]);
    if (isUnderCircle || taken.length === before) continue;
    context.beginPath();
    context.arc(at.x, at.y, DOT, 0, 2 * Math.PI);
    context.fill();
  }
}
