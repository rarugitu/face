/** What fingers on a photo mean. Only numbers, so that it can be tested without a phone. */

export interface Point {
  x: number;
  y: number;
}

export interface Size {
  width: number;
  height: number;
}

/** Which place on the photo is at which place of the area around it, and how large the photo is. */
export interface View {
  /** Pixels on the page for each pixel of the photo. */
  scale: number;
  onPhoto: Point;
  inArea: Point;
}

const EDGE = 30; // where phones have their own swipe for going back
const SHORTEST_SWIPE = 50;
const LARGEST_SCALE = 2;
const CLEARLY = 1.1; // less than this can be an accident

export const isAtEdge = (x: number, width: number) =>
  x < EDGE || x > width - EDGE;

/** Pulling the photo to the left brings the next one, like turning a page. */
export function swipeOf(from: Point, to: Point): "previous" | "next" | null {
  const right = to.x - from.x;
  const down = to.y - from.y;
  if (Math.abs(right) < SHORTEST_SWIPE) return null;
  if (Math.abs(right) < 2 * Math.abs(down)) return null;
  return right > 0 ? "previous" : "next";
}

export const distance = (one: Point, other: Point) =>
  Math.hypot(one.x - other.x, one.y - other.y);

export const middle = (one: Point, other: Point): Point => ({
  x: (one.x + other.x) / 2,
  y: (one.y + other.y) / 2,
});

/** Shows the whole photo, but never larger than it is. The styles of `.picture` do the same. */
export const wholeScale = (photo: Size, area: Size) =>
  Math.min(area.width / photo.width, area.height / photo.height, 1);

/** No smaller than the whole photo, and not so large that only squares are left. */
export const limitScale = (scale: number, whole: number) =>
  Math.min(Math.max(scale, whole), LARGEST_SCALE);

/**
 * How large the full size starts on a phone: each pixel of the photo is one of the screen. A page
 * pixel has two or three of those, so ten screens of photo become three or four. It is always
 * clearly larger than the whole photo, if the photo has enough pixels.
 */
export const startScale = (whole: number, screenPixels: number) =>
  Math.max(1 / screenPixels, Math.min(2 * whole, 1));

export const isClearlyLarger = (scale: number, whole: number) =>
  scale > whole * CLEARLY;

/** A photo that is smaller than the area is in its middle. */
const spare = (area: number, photo: number) => Math.max(0, (area - photo) / 2);

/** Which place on the photo is at this place of the area. */
export const placeOnPhoto = (
  inArea: Point,
  scroll: Point,
  scale: number,
  photo: Size,
  area: Size,
): Point => ({
  x: (scroll.x + inArea.x - spare(area.width, photo.width * scale)) / scale,
  y: (scroll.y + inArea.y - spare(area.height, photo.height * scale)) / scale,
});

/** How far to scroll to get this view. The browser stops at the edges of the photo by itself. */
export const scrollFor = (view: View, photo: Size, area: Size): Point => ({
  x:
    view.onPhoto.x * view.scale +
    spare(area.width, photo.width * view.scale) -
    view.inArea.x,
  y:
    view.onPhoto.y * view.scale +
    spare(area.height, photo.height * view.scale) -
    view.inArea.y,
});
