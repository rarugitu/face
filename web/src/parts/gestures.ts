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
const FIRST_STEP = 6; // pixels until it is clear where a finger goes
const FAR = 1 / 4; // of the width: a pull this long leads on, however slow
const FAST = 0.4; // pixels for each millisecond: so does a pull this fast
const SHORTEST_FLICK = 10;
const MEASURED = 100; // milliseconds: a finger that rests before it lifts is not fast
const LONGEST_GLIDE = 300; // milliseconds
const SHORTEST_GLIDE = 150;
const LARGEST_SCALE = 2;
const CLEARLY = 1.1; // less than this can be an accident

export const isAtEdge = (x: number, width: number) =>
  x < EDGE || x > width - EDGE;

/** The next photo is on the right, and the one before on the left. */
export type Side = -1 | 1;

/** The numbers of the photos beside the open one: null is nothing, and undefined is not known yet. */
export interface Neighbours {
  previous: number | null | undefined;
  next: number | null | undefined;
}

/** Whether a finger moves the photo to a side. Null until that is clear. */
export function goesSideways(from: Point, to: Point): boolean | null {
  if (distance(from, to) < FIRST_STEP) return null;
  return Math.abs(to.x - from.x) > Math.abs(to.y - from.y);
}

/** Follows less and less, and never reaches half of the way. */
const resist = (pull: number, step: number) =>
  Math.sign(pull) * (step / 2) * (1 - 1 / (Math.abs(pull) / step + 1));

/**
 * Where the photo is when a finger pulls it from one place. `step` is the way to the photo beside
 * it, which is the farthest it goes. Without a photo there, it resists.
 */
export function pulledTo(
  from: number,
  moved: number,
  { previous, next }: Neighbours,
  step: number,
): number {
  const to = from + moved;
  const [most, least] = [Math.max(from, 0), Math.min(from, 0)];
  if (to > most && typeof previous !== "number")
    return most + resist(to - most, step);
  if (to < least && typeof next !== "number")
    return least + resist(to - least, step);
  return Math.min(Math.max(to, -step), step);
}

/** Pixels for each millisecond at the end of a movement, and negative to the left. */
export function speedOf(points: { x: number; time: number }[]): number {
  const last = points.at(-1);
  const first = points.find(({ time }) => last && last.time - time <= MEASURED);
  if (!last || !first) return 0;
  return (last.x - first.x) / Math.max(last.time - first.time, 1);
}

/** To which photo a finger pulled, like turning a page. Null is back to the open one. */
export function swipeTo(pull: {
  /** How far the finger went. */
  moved: number;
  speed: number;
  /** Where the photo is now. Not the same as `moved` when the finger caught it on its way. */
  offset: number;
  width: number;
}): Side | null {
  const { moved, speed, offset, width } = pull;
  if (Math.abs(speed) >= FAST) {
    // At the end, someone who changes their mind goes the other way.
    const isFlick = Math.abs(moved) >= SHORTEST_FLICK && moved * speed > 0;
    if (!isFlick) return null;
    return speed < 0 ? 1 : -1;
  }
  if (Math.abs(offset) < width * FAR) return null;
  return offset < 0 ? 1 : -1;
}

/** Milliseconds for the rest of the way. It starts about as fast as the finger was. */
export function glideTime(way: number, speed: number): number {
  const time = (3 * Math.abs(way)) / Math.abs(speed); // the easing starts 3 times as fast
  return Math.min(Math.max(time, SHORTEST_GLIDE), LONGEST_GLIDE);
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
