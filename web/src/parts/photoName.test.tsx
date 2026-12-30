import { expect, test } from "vitest";
import { photoName } from "./photoName";

const strange = "A0180600-BAA2-435C-8CD9-1891BCE1FEF8_1_102_o.jpeg";
const taken = "2023-07-01T12:30:05";

test("shows the date instead of a name that says nothing", () => {
  expect(photoName(strange, taken)).toMatch(
    /^Photo from July 1, 2023.*12:30.PM$/,
  );
});

test("keeps the name when it is useful, or when the date is unknown", () => {
  expect(photoName("IMG_1234.HEIC", taken)).toBe("IMG_1234.HEIC");
  expect(photoName(strange, null)).toBe(strange);
});
