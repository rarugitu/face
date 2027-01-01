import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, test } from "vitest";
import type { ListedPhoto } from "../api";
import { text } from "../text";
import { PhotoGrid } from "./PhotoGrid";

const photo = (id: number, more: Partial<ListedPhoto> = {}): ListedPhoto => ({
  ...{ id, taken_at: null, kind: "photo", length_ms: null, copies: 0 },
  ...more,
});
const movie = (id: number, length_ms: number, taken_at: string | null = null) =>
  photo(id, { kind: "movie", length_ms, taken_at });

test("every photo is a link that says what it is", () => {
  const photos = [photo(1, { taken_at: "2023-07-01T23:30:05" }), photo(2)];
  render(<PhotoGrid photos={photos} />, { wrapper: MemoryRouter });
  expect(
    screen.getByRole("link", { name: text.photoFrom("July 1, 2023") }),
  ).toHaveAttribute("href", "/photos/1");
  expect(
    screen.getByRole("link", { name: text.photoWithoutDate }),
  ).toHaveAttribute("href", "/photos/2");
});

test("a photo with copies says how many there are", () => {
  render(<PhotoGrid photos={[photo(1, { copies: 2 }), photo(2)]} />, {
    wrapper: MemoryRouter,
  });
  const [first, second] = screen.getAllByRole("link");
  expect(first).toHaveAccessibleName(
    `${text.photoWithoutDate} ${text.moreCopies(2)}`,
  );
  expect(second).toHaveAccessibleName(text.photoWithoutDate);
});

test("a movie shows its length, and says it in words", () => {
  const photos = [
    movie(1, 12_400, "2023-07-01T23:30:05"),
    movie(2, 3_930_000),
    movie(3, 300),
    photo(4),
  ];
  render(<PhotoGrid photos={photos} />, { wrapper: MemoryRouter });
  const links = screen.getAllByRole("link");
  expect(links.map((link) => link.textContent.trim())).toEqual([
    "0:12",
    "1:05:30",
    "0:01",
    "",
  ]);
  expect(links[0]).toHaveAccessibleName(
    "Movie from July 1, 2023, 12 seconds long",
  );
  expect(links[1]).toHaveAccessibleName(
    "Movie without a date, 1 hour, 5 minutes, and 30 seconds long",
  );
  // A list that is not about faces opens a movie at its start.
  expect(links[0]).toHaveAttribute("href", "/photos/1");
});

test("in a list of faces, a movie opens when the face comes into view", () => {
  const photos = [
    { ...movie(1, 60_000), seen_from_ms: 12_000 },
    { ...photo(2), seen_from_ms: null },
  ];
  render(<PhotoGrid photos={photos} />, { wrapper: MemoryRouter });
  const [first, second] = screen.getAllByRole("link");
  expect(first).toHaveAttribute("href", "/photos/1?at=12000");
  expect(second).toHaveAttribute("href", "/photos/2");
});
