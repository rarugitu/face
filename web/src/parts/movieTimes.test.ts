import { expect, test } from "vitest";
import {
  addressOfFace,
  clockTime,
  faceIn,
  lengthInSeconds,
  momentIn,
  withMoment,
  withoutMoment,
} from "./movieTimes";

test.each([
  [0, "0:00"],
  [12_999, "0:12"],
  [65_000, "1:05"],
  [600_000, "10:00"],
  [3_600_000, "1:00:00"],
  [3_930_000, "1:05:30"],
])("%i thousandths of a second are %s", (ms, time) => {
  expect(clockTime(ms)).toBe(time);
});

test("a movie of less than a second has a length", () => {
  expect(lengthInSeconds(400)).toBe(1);
  expect(lengthInSeconds(12_999)).toBe(12);
});

test("the moment stands beside the search in the address", () => {
  const search = "?with=1&with=2&at=5&face=3";
  expect(withMoment(search, 12_000)).toBe("?with=1&with=2&at=12000");
  expect(withoutMoment(search)).toBe("?with=1&with=2");
  expect(withoutMoment("?at=5")).toBe("");
  expect(momentIn(search)).toBe(5);
  expect(faceIn(search)).toBe(3);
  expect(faceIn("?face=x")).toBeUndefined();
  for (const wrong of ["", "?at=", "?at=-1", "?at=1.5", "?at=soon"])
    expect(momentIn(wrong)).toBeUndefined();
});

test("a face leads to its photo, or to its moment in a movie", () => {
  expect(addressOfFace({ photo_id: 7, seen_from_ms: null })).toBe("/photos/7");
  expect(addressOfFace({ photo_id: 7, seen_from_ms: 0 })).toBe(
    "/photos/7?at=0",
  );
  expect(addressOfFace({ id: 3, photo_id: 7, seen_from_ms: 0 })).toBe(
    "/photos/7?at=0&face=3",
  );
  expect(addressOfFace({ id: 3, photo_id: 7, seen_from_ms: null })).toBe(
    "/photos/7",
  );
});
