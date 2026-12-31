import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, test } from "vitest";
import { text } from "../text/en";
import { PhotoGrid } from "./PhotoGrid";

test("every photo is a link that says what it is", () => {
  const photos = [
    { id: 1, preview: "/1.jpg", takenAt: "2023-07-01T23:30:05", copies: 0 },
    { id: 2, preview: "/2.jpg", takenAt: null, copies: 0 },
  ];
  render(<PhotoGrid photos={photos} />, { wrapper: MemoryRouter });
  expect(
    screen.getByRole("link", { name: text.photoFrom("July 1, 2023") }),
  ).toHaveAttribute("href", "/photos/1");
  expect(
    screen.getByRole("link", { name: text.photoWithoutDate }),
  ).toHaveAttribute("href", "/photos/2");
});

test("a photo with copies says how many there are", () => {
  const photos = [
    { id: 1, preview: "/1.jpg", takenAt: null, copies: 2 },
    { id: 2, preview: "/2.jpg", takenAt: null, copies: 0 },
  ];
  render(<PhotoGrid photos={photos} />, { wrapper: MemoryRouter });
  const [first, second] = screen.getAllByRole("link");
  expect(first).toHaveAccessibleName(
    `${text.photoWithoutDate} ${text.moreCopies(2)}`,
  );
  expect(second).toHaveAccessibleName(text.photoWithoutDate);
});
