import { expect, test } from "vitest";
import {
  glideTime,
  goesSideways,
  isAtEdge,
  isClearlyLarger,
  limitScale,
  placeOnPhoto,
  pulledTo,
  scrollFor,
  speedOf,
  startScale,
  swipeTo,
  wholeScale,
} from "./gestures";

const photo = { width: 4000, height: 3000 };
const area = { width: 400, height: 600 };

test("a finger goes sideways or not, once that is clear", () => {
  const from = { x: 200, y: 300 };
  expect(goesSideways(from, { x: 196, y: 303 })).toBeNull();
  expect(goesSideways(from, { x: 190, y: 305 })).toBe(true);
  expect(goesSideways(from, { x: 205, y: 290 })).toBe(false);
});

test("the speed of a finger is that of the end", () => {
  const slowThenFast = [
    { x: 0, time: 0 },
    { x: -10, time: 500 },
    { x: -60, time: 550 },
  ];
  expect(speedOf(slowThenFast)).toBe(-1);
  // Resting before it lifts.
  expect(speedOf([...slowThenFast, { x: -60, time: 700 }])).toBe(0);
  expect(speedOf([])).toBe(0);
  // Some browsers give two events the same time.
  expect(speedOf([0, 30].map((x) => ({ x, time: 5 })))).toBe(30);
});

test("a swipe is long or fast", () => {
  const swipe = (moved: number, speed: number, offset = moved) =>
    swipeTo({ moved, speed, offset, width: 400 });
  expect([swipe(-100, 0), swipe(100, 0)]).toEqual([1, -1]);
  expect([swipe(-99, 0), swipe(99, 0.3)]).toEqual([null, null]);
  expect([swipe(-20, -0.5), swipe(20, 0.5)]).toEqual([1, -1]);
  expect(swipe(-5, -2)).toBeNull(); // hardly a movement
  expect(swipe(-200, 0.5)).toBeNull(); // changed their mind
  // The finger caught the photo when it had just come in from the right.
  expect(swipe(-50, -1, 250)).toBe(1);
  expect(swipe(-50, 0, 250)).toBe(-1);
});

test("a photo follows the finger, and resists where there is no other", () => {
  const both = { previous: 1, next: 2 };
  const none = { previous: null, next: undefined };
  expect(pulledTo(0, -120, both, 400)).toBe(-120);
  expect(pulledTo(300, 200, both, 400)).toBe(400); // no farther than the other photo
  const [short, long, longest] = [50, 200, 4000].map((moved) =>
    pulledTo(0, moved, none, 400),
  );
  expect(short).toBeCloseTo(22, 0);
  expect(long).toBeCloseTo(67, 0);
  expect(longest).toBeLessThan(200);
  expect(pulledTo(0, -50, none, 400)).toBe(-(short ?? 0));
  // Caught on its way back, it does not jump.
  expect(pulledTo(-60, 0, none, 400)).toBe(-60);
  expect(pulledTo(-60, 30, none, 400)).toBe(-30);
});

test("a glide is as fast as the finger, within limits", () => {
  expect(glideTime(-300, 0)).toBe(300);
  expect(glideTime(-300, -4)).toBe(225);
  expect(glideTime(10, 4)).toBe(150);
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
