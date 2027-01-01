import { act, fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type { ListedPhoto, Person, SearchPage } from "../api";
import { App } from "../App";
import { dayName } from "../parts/searchAddress";
import { text } from "../text";

const anna: Person = {
  ...{ id: 1, name: "Anna", hidden: false },
  ...{ faces: 4, photos: 4, movies: 0 },
  ...{ face_id: 10, face_chosen: false },
};

const listed = (
  id: number,
  taken_at: string | null,
  kind: ListedPhoto["kind"] = "photo",
): ListedPhoto => ({
  ...{
    id,
    taken_at,
    kind,
    length_ms: kind === "movie" ? 4000 : null,
    copies: 0,
  },
});

const NEWEST = [
  listed(4, "2024-06-01T10:00:00"),
  listed(3, "2024-01-02T08:00:00"),
  listed(2, "2020-05-05T12:00:00", "movie"),
  listed(1, null),
];
const OLDEST = [NEWEST[2], NEWEST[1], NEWEST[0], NEWEST[3]].filter(
  (photo) => photo !== undefined,
);

const page = (photos: ListedPhoto[]): SearchPage => ({
  photos,
  next: null,
  total: photos.length,
  movies: photos.filter((photo) => photo.kind === "movie").length,
  left_out: [],
});

let asked: string[];
let personStatus: number;

beforeEach(() => {
  asked = [];
  personStatus = 200;
});

function reply(address: string): Promise<Response> {
  const url = new URL(address, "http://face.test");
  const { pathname, searchParams } = url;
  if (pathname === "/api/session")
    return Promise.resolve(
      Response.json({
        needs_setup: false,
        account: { name: "Owner", role: "owner" },
      }),
    );
  if (pathname === "/api/questions")
    return Promise.resolve(Response.json({ open: 0, questions: [] }));
  if (pathname === "/api/people/1")
    return Promise.resolve(
      personStatus === 200
        ? Response.json(anna)
        : Response.json({ detail: "gone" }, { status: personStatus }),
    );
  if (pathname !== "/api/search")
    return Promise.resolve(new Response(null, { status: 404 }));
  if (!searchParams.has("limit")) asked.push(url.search.slice(1));
  if (personStatus === 404)
    return Promise.resolve(
      Response.json(
        { detail: { problem: "unknown_people", people: [1] } },
        { status: 404 },
      ),
    );
  const oldest = searchParams.get("order") === "oldest";
  return Promise.resolve(Response.json(page(oldest ? OLDEST : NEWEST)));
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
}

async function open(search = "") {
  window.history.replaceState(null, "", `/people/1/time${search}`);
  vi.stubGlobal("fetch", vi.fn(reply));
  render(<App />);
  await screen.findByRole("heading", {
    level: 1,
    name: text.timeTravelOf("Anna"),
  });
  await settle();
}

const shown = () =>
  screen
    .getAllByRole("link", {
      name: /^(Photo|Movie) from |^Movie without|^Photo without/,
    })
    .map((link) => link.getAttribute("href"));

test("shows the person's pictures from newest to oldest, one year at a time", async () => {
  await open();
  expect(asked).toEqual(["with=1"]);
  expect(
    screen.getByRole("heading", { level: 2, name: "2024" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("heading", { level: 2, name: "2020" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("heading", { level: 2, name: text.withoutDate }),
  ).toBeInTheDocument();
  expect(shown()).toEqual([
    "/people/1/time/photos/4",
    "/people/1/time/photos/3",
    "/people/1/time/photos/2",
    "/people/1/time/photos/1",
  ]);
  expect(screen.getByText(dayName("2024-06-01"))).toBeInTheDocument();
  const order = screen.getByRole("navigation", { name: text.timeOrder });
  expect(order).toBeInTheDocument();
  expect(screen.getByRole("link", { name: text.newestFirst })).toHaveAttribute(
    "aria-current",
    "page",
  );
});

test("the other time order is a link, and starts again from the first page", async () => {
  await open("?order=newest&after=2024-01-02T08:00:00_3");
  fireEvent.click(screen.getByRole("link", { name: text.oldestFirst }));
  await settle();
  expect(window.location.pathname + window.location.search).toBe(
    "/people/1/time?order=oldest",
  );
  expect(asked.at(-1)).toBe("with=1&order=oldest");
  expect(shown()).toEqual([
    "/people/1/time/photos/2?order=oldest",
    "/people/1/time/photos/3?order=oldest",
    "/people/1/time/photos/4?order=oldest",
    "/people/1/time/photos/1?order=oldest",
  ]);
  expect(screen.getByRole("link", { name: text.oldestFirst })).toHaveAttribute(
    "aria-current",
    "page",
  );
});

test("says so when the person has disappeared", async () => {
  personStatus = 404;
  window.history.replaceState(null, "", "/people/1/time");
  vi.stubGlobal("fetch", vi.fn(reply));
  render(<App />);
  expect(
    await screen.findByRole("heading", { level: 1, name: text.personGone }),
  ).toBeInTheDocument();
});
