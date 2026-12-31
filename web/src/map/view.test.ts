import { expect, test } from "vitest";
import type { Area } from "../api";
import {
  areaOf,
  fitView,
  holds,
  isInBox,
  isView,
  LARGEST_ZOOM,
  limitView,
  moveView,
  pointOf,
  smallestZoom,
  type View,
  widthAt,
  zoomView,
} from "./view";

const size = { width: 800, height: 500 };
const phone = { width: 360, height: 400 };
const krakow = { x: 0.5554, y: 0.3388 };
const area = (left: number, top: number, right: number, bottom: number) =>
  ({ left, top, right, bottom }) satisfies Area;

test("the map always fills its box, and never shows a photo twice", () => {
  for (const box of [size, phone]) {
    expect(widthAt(smallestZoom(box))).toBeCloseTo(
      Math.max(box.width, box.height),
    );
    const { x, y, zoom } = limitView({ x: -0.2, y: 7, zoom: -3 }, box);
    expect(x).toBeCloseTo(0.8);
    expect(y).toBeCloseTo(1 - box.height / 2 / widthAt(zoom));
  }
  expect(limitView({ x: 0, y: 0, zoom: 99 }, size).zoom).toBe(LARGEST_ZOOM);
});

test("what is under the mouse stays there while zooming", () => {
  const at = { x: 120, y: 430 };
  const place = (view: View) => ({
    x: view.x + (at.x - size.width / 2) / widthAt(view.zoom),
    y: view.y + (at.y - size.height / 2) / widthAt(view.zoom),
  });
  const before = { ...krakow, zoom: 6 };
  const after = zoomView(before, 1.5, at, size);
  expect(after.zoom).toBe(7.5);
  expect(place(after).x).toBeCloseTo(place(before).x);
  expect(place(after).y).toBeCloseTo(place(before).y);
  // At the limit, nothing moves any more.
  const closest = { ...krakow, zoom: LARGEST_ZOOM };
  expect(zoomView(closest, 1, at, size)).toEqual(closest);
});

test("the map goes on across the date line", () => {
  const view = moveView({ x: 0.999, y: 0.5, zoom: 5 }, 81.92, 0, size);
  expect(view.x).toBeCloseTo(0.009);
  const seen = areaOf(view, size);
  expect(seen.left).toBeGreaterThan(0.9);
  expect(seen.right).toBeGreaterThan(1);
  // One place on each side of it, next to each other.
  const west = pointOf({ x: 0.999, y: 0.5 }, view, size);
  const east = pointOf({ x: 0.001, y: 0.5 }, view, size);
  expect(east.x - west.x).toBeCloseTo(0.002 * widthAt(5));
  expect(isInBox(west, size) && isInBox(east, size)).toBe(true);
});

test("all photos of a place are in sight", () => {
  for (const place of [
    area(0.55, 0.33, 0.56, 0.35),
    area(0.99, 0.5, 1.01, 0.51),
    area(0.4, 0.3, 0.41, 0.6),
  ])
    for (const box of [size, phone]) {
      const view = fitView(place, box);
      for (const [x, y] of [
        [place.left, place.top],
        [place.right, place.bottom],
      ] as const)
        expect(isInBox(pointOf({ x, y }, view, box), box)).toBe(true);
    }
  // A single place, with its surroundings.
  const { x, y } = krakow;
  expect(fitView(area(x, y, x, y), size)).toEqual({ x, y, zoom: 9 });
  expect(fitView(null, size).zoom).toBe(smallestZoom(size));
});

test("the place with the most photos is in the middle when not all fit", () => {
  const world = area(0.1, 0.2, 0.95, 0.7);
  const { x, y } = krakow;
  expect(fitView(world, phone, area(x, y, x, y)).x).toBeCloseTo(x);
  const small = area(0.55, 0.33, 0.56, 0.35);
  expect(fitView(small, phone, world).x).toBeCloseTo(0.555);
});

test("nothing new is needed while the box stays in what is known", () => {
  const view = { x: 0.001, y: 0.4, zoom: 6 };
  const known = areaOf(view, size, 0.5);
  expect(holds(known, areaOf(view, size))).toBe(true);
  expect(holds(known, areaOf(moveView(view, -390, 200, size), size))).toBe(
    true,
  );
  expect(holds(known, areaOf(moveView(view, -410, 0, size), size))).toBe(false);
  expect(holds(known, areaOf(moveView(view, 0, 260, size), size))).toBe(false);
  // The server refuses more than once around the world.
  const world = areaOf(limitView({ x: 0.3, y: 0.5, zoom: 0 }, size), size, 0.5);
  expect(world.right - world.left).toBeLessThanOrEqual(1);
  expect(holds(world, areaOf(view, size))).toBe(true);
});

test("only a whole view is taken from the history", () => {
  expect(isView({ x: 0, y: 0, zoom: 3 })).toBe(true);
  for (const other of [undefined, null, 3, {}, { x: 0, y: "0", zoom: NaN }])
    expect(isView(other)).toBe(false);
});
