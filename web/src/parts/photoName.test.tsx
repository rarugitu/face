import { expect, test } from "vitest";
import { photoName } from "./photoName";

const strange = "A0180600-BAA2-435C-8CD9-1891BCE1FEF8_1_102_o.jpeg";
const taken = "2023-07-01T12:30:05";

test.each([
  strange,
  "IMG_1234.HEIC",
  "IMG_E1234.jpg",
  "IMG_1234 (2).jpg",
  "_DSC0123.JPG",
  "DSCN0123.JPG",
  "P1010001.JPG",
  "PXL_20230701_123005123.MP.jpg",
  "IMG-20230701-WA0001.jpg",
])("shows the date instead of %s, which says nothing", (name) => {
  expect(photoName(name, taken)).toMatch(/^Photo from July 1, 2023.*12:30.PM$/);
  expect(photoName(name, null)).toBe(name);
});

test.each([
  "Anna on the beach.jpg",
  "IMG_1234 Anna.jpg",
  "Paris 2023.jpg",
  "P1.jpg",
  "202307011230.jpg",
])("keeps %s, which says something", (name) => {
  expect(photoName(name, taken)).toBe(name);
});
