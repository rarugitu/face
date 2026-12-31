/**
 * Which part of the map is on the page. Only numbers, so that it can be tested without a browser.
 * Places are fractions of the width and height of the map, from 0 to 1, as on the server.
 */
import type { Area } from "../api";
import type { Point, Size } from "../parts/gestures";

export interface View {
  /** What is in the middle. */
  x: number;
  y: number;
  /** One more makes the map twice as wide. */
  zoom: number;
}

/** The same as on the server. */
export const LARGEST_ZOOM = 13;
/** For a single town. Its surroundings help to see where it is. */
const CLOSE = 9;
/** For a single photo. Close enough for the names of all towns around it. */
const CLOSER = 11;
const TINY = 1e-9; // what rounding can change
const MARGIN = 48; // pixels around everything that has to be in sight, so that circles fit

/** How wide and high the whole map is, in pixels. */
export const widthAt = (zoom: number) => 256 * 2 ** zoom;

const within = (value: number, least: number, most: number) =>
  Math.min(Math.max(value, least), most);
/** What is left after going around the world. */
const turned = (x: number) => (x >= 0 && x < 1 ? x : ((x % 1) + 1) % 1);

/** The map always fills its box, so no photo is in it twice. */
export const smallestZoom = ({ width, height }: Size) =>
  within(Math.log2(Math.max(width, height, 1) / 256), 0, LARGEST_ZOOM);

export function limitView(view: View, size: Size): View {
  const zoom = within(view.zoom, smallestZoom(size), LARGEST_ZOOM);
  const half = Math.min(size.height / 2 / widthAt(zoom), 0.5);
  return { x: turned(view.x), y: within(view.y, half, 1 - half), zoom };
}

/** Looks further to the right and down, by this many pixels. */
export function moveView(view: View, right: number, down: number, size: Size) {
  const width = widthAt(view.zoom);
  return limitView(
    { ...view, x: view.x + right / width, y: view.y + down / width },
    size,
  );
}

/** Zooms, and keeps what is at this place of the box where it is. */
export function zoomView(view: View, by: number, at: Point, size: Size): View {
  const { zoom } = limitView({ ...view, zoom: view.zoom + by }, size);
  const change = 1 / widthAt(view.zoom) - 1 / widthAt(zoom);
  return limitView(
    {
      x: view.x + (at.x - size.width / 2) * change,
      y: view.y + (at.y - size.height / 2) * change,
      zoom,
    },
    size,
  );
}

/** The map with this spot in the middle, and the square that finds the photos there. */
export function lookAt({ x, y }: Point) {
  const many = 8 * 2 ** CLOSER; // the same squares as on the server
  const numberOf = (fraction: number) =>
    Math.min(Math.floor(fraction * many), many - 1);
  return {
    view: { x, y, zoom: CLOSER },
    circle: { zoom: CLOSER, column: numberOf(x), row: numberOf(y) },
  };
}

const middleOf = ({ left, top, right, bottom }: Area): Point => ({
  x: (left + right) / 2,
  y: (top + bottom) / 2,
});

/**
 * Shows all of an area, or the whole world. When the area is too large for the box, `main` is in
 * the middle.
 */
export function fitView(area: Area | null, size: Size, main?: Area): View {
  if (!area) return limitView({ x: 0.5, y: 0.4, zoom: 0 }, size);
  const { left, top, right, bottom } = area;
  const room = (pixels: number) => Math.max(pixels - 2 * MARGIN, 1);
  const zoom = Math.min(
    Math.log2(room(size.width) / 256 / (right - left)),
    Math.log2(room(size.height) / 256 / (bottom - top)),
    CLOSE,
  );
  const isTooLarge = zoom < smallestZoom(size);
  return limitView({ ...middleOf((isTooLarge && main) || area), zoom }, size);
}

/** The part of the map that is in the box, and as much around it as `more` times its size. */
export function areaOf(view: View, size: Size, more = 0): Area {
  const scale = (0.5 + more) / widthAt(view.zoom);
  const half = Math.min(size.width * scale, 0.5);
  const left = turned(view.x - half);
  return {
    left,
    right: Math.min(left + 2 * half, left + 1),
    top: Math.max(view.y - size.height * scale, 0),
    bottom: Math.min(view.y + size.height * scale, 1),
  };
}

export const holds = (outer: Area, inner: Area) =>
  outer.top <= inner.top &&
  outer.bottom >= inner.bottom &&
  (outer.right - outer.left > 1 - TINY ||
    turned(inner.left - outer.left) + inner.right - inner.left <=
      outer.right - outer.left);

/** Where a place is in the box, in pixels. The map goes on across the date line. */
export function pointOf(place: Point, view: View, size: Size): Point {
  const width = widthAt(view.zoom);
  const right = turned(place.x - view.x + 0.5) - 0.5;
  return {
    x: size.width / 2 + right * width,
    y: size.height / 2 + (place.y - view.y) * width,
  };
}

export const isInBox = ({ x, y }: Point, { width, height }: Size) =>
  x >= 0 && y >= 0 && x <= width && y <= height;

/** What the page keeps in the history of the browser. It may come from an older version. */
export function isView(value: unknown): value is View {
  if (typeof value !== "object" || value === null) return false;
  const { x, y, zoom } = value as Partial<Record<keyof View, unknown>>;
  return [x, y, zoom].every((number) => Number.isFinite(number));
}
