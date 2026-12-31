import { expect, test } from "vitest";
import {
  isAtEdge,
  isClearlyLarger,
  limitScale,
  placeOnPhoto,
  scrollFor,
  startScale,
  swipeOf,
  wholeScale,
} from "./gestures";

const photo = { width: 4000, height: 3000 };
const area = { width: 400, height: 600 };

test("a swipe is long and goes sideways", () => {
  const from = { x: 200, y: 300 };
  expect(swipeOf(from, { x: 100, y: 310 })).toBe("next");
  expect(swipeOf(from, { x: 300, y: 270 })).toBe("previous");
  expect(swipeOf(from, { x: 160, y: 300 })).toBeNull(); // too short
  expect(swipeOf(from, { x: 100, y: 380 })).toBeNull(); // too steep
  expect(swipeOf(from, { x: 200, y: 100 })).toBeNull();
});

test("the edges of the screen belong to the browser", () => {
  expect([0, 29, 30, 200, 360, 361].map((x) => isAtEdge(x, 390))).toEqual([
    ...[true, true, false],
    ...[false, false, true],
  ]);
});

test("the whole photo fits, and is never larger than it is", () => {
  expect(wholeScale(photo, area)).toBe(0.1);
  expect(wholeScale({ width: 1000, height: 6000 }, area)).toBe(0.1);
  expect(wholeScale({ width: 40, height: 30 }, area)).toBe(1);
});

test("zooming stops at the whole photo and at its double size", () => {
  expect(limitScale(0.05, 0.1)).toBe(0.1);
  expect(limitScale(0.5, 0.1)).toBe(0.5);
  expect(limitScale(5, 0.1)).toBe(2);
  expect(isClearlyLarger(0.105, 0.1)).toBe(false);
  expect(isClearlyLarger(0.12, 0.1)).toBe(true);
});

test("the full size starts with one pixel of the photo on each of the screen", () => {
  expect(startScale(0.1, 2)).toBe(0.5);
  expect(startScale(0.1, 1)).toBe(1);
  // A smaller photo still gets clearly larger, as far as it has pixels.
  expect(startScale(0.4, 3)).toBe(0.8);
  expect(startScale(0.8, 3)).toBe(1);
});

test("what is between the fingers stays there while zooming", () => {
  const inArea = { x: 100, y: 200 };
  const scroll = { x: 700, y: 500 };
  const onPhoto = placeOnPhoto(inArea, scroll, 0.5, photo, area);
  expect(onPhoto).toEqual({ x: 1600, y: 1400 });
  expect(scrollFor({ scale: 0.5, onPhoto, inArea }, photo, area)).toEqual(
    scroll,
  );
  const larger = scrollFor({ scale: 1, onPhoto, inArea }, photo, area);
  expect(placeOnPhoto(inArea, larger, 1, photo, area)).toEqual(onPhoto);
});

test("a photo that is smaller than the area is in its middle", () => {
  // 400 x 300, with 150 free above it.
  const none = { x: 0, y: 0 };
  const place = placeOnPhoto({ x: 200, y: 150 }, none, 0.1, photo, area);
  expect(place).toEqual({ x: 2000, y: 0 });
});
