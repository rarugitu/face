import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, test } from "vitest";
import { text } from "../text/en";
import { PhotoGrid } from "./PhotoGrid";

test("photos can be shown without a link", () => {
  const photos = [{ id: 1, preview: "/1.jpg", takenAt: null }];
  render(<PhotoGrid photos={photos} linked={false} />);
  expect(
    screen.getByRole("img", { name: text.photoWithoutDate }),
  ).toHaveAttribute("src", "/1.jpg");
  expect(screen.queryByRole("link")).not.toBeInTheDocument();
});

test("every photo is a link that says what it is", () => {
  const photos = [
    { id: 1, preview: "/1.jpg", takenAt: "2023-07-01T23:30:05" },
    { id: 2, preview: "/2.jpg", takenAt: null },
  ];
  render(<PhotoGrid photos={photos} />, { wrapper: MemoryRouter });
  expect(
    screen.getByRole("link", { name: text.photoFrom("July 1, 2023") }),
  ).toHaveAttribute("href", "/photos/1");
  expect(
    screen.getByRole("link", { name: text.photoWithoutDate }),
  ).toHaveAttribute("href", "/photos/2");
});
