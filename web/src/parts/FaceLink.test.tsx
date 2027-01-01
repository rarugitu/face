import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { expect, test } from "vitest";
import type { FaceDetails } from "../api";
import { text } from "../text";
import { FaceLink } from "./FaceLink";
import { MayChange } from "./mayChange";

const face = (person: FaceDetails["person"]): FaceDetails => ({
  ...{ id: 15, left: 0.1, top: 0.1, right: 0.2, bottom: 0.2, person },
  ...{ seen_from_ms: null, seen_at_ms: null, seen_to_ms: null },
});

function show(person: FaceDetails["person"], mayChange = true) {
  render(
    <MemoryRouter>
      <MayChange value={mayChange}>
        <FaceLink face={face(person)} onChange={() => undefined} />
      </MayChange>
    </MemoryRouter>,
  );
}

test.each([
  ["in a group", { id: 7, name: null }, "/people/7"],
  ["in no group", null, "/search/face/15"],
])("a face without a name %s can get one", (_, person, address) => {
  show(person);
  expect(screen.getByRole("link", { name: text.nameThisFace })).toHaveAttribute(
    "href",
    address,
  );
});

test("visitors are not asked who it is", () => {
  show(null, false);
  expect(screen.queryByRole("link", { name: text.nameThisFace })).toBeNull();
  screen.getByRole("link", { name: text.findSimilar });
});
