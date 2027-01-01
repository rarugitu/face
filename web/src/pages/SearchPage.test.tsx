import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type { ListedPhoto, Person, SearchChoices, SearchPage } from "../api";
import { App } from "../App";
import { text } from "../text";

const person = (id: number, name: string | null): Person => ({
  ...{ id, name, hidden: false },
  ...{ faces: 3, photos: 2, movies: 0 },
  ...{ face_id: id * 10, face_chosen: false },
});

const KRAKOW = 3094802;
const choices: SearchChoices = {
  photos: 200,
  movies: 0,
  first_day: "2001-05-01",
  last_day: "2026-12-24",
  without_date: 12,
  without_location: 7,
  without_town: 3,
  countries: [
    {
      code: "PL",
      photos: 120,
      towns: [
        { id: KRAKOW, name: "Kraków", photos: 100 },
        { id: 5, name: "Gdynia", photos: 20 },
      ],
    },
    { code: "FR", photos: 4, towns: [{ id: 6, name: "Paris", photos: 4 }] },
  ],
};

const listed = (id: number): ListedPhoto => ({
  ...{ id, taken_at: null, kind: "photo", length_ms: null, copies: 0 },
});

const page = (total: number, more: Partial<SearchPage> = {}): SearchPage => ({
  photos: Array.from({ length: Math.min(total, 60) }, (_, index) =>
    listed(total - index),
  ),
  next: null,
  total,
  movies: 0,
  left_out: [],
  ...more,
});

const refuse = (status: number, detail: unknown) =>
  Response.json({ detail }, { status });

type Reply = SearchPage | Response | Promise<Response>;

/** What the server has. A test can change it at any time. */
let server: {
  named: Person[];
  others: Person[];
  choices: () => Response;
  find: (query: URLSearchParams) => Reply;
  /** The searches for a page of photos, in the order in which they came. */
  asked: string[];
};

beforeEach(() => {
  server = {
    named: [person(1, "Anna"), person(2, "Łukasz"), person(3, "Tom")],
    others: [],
    choices: () => Response.json(choices),
    find: () => page(2),
    asked: [],
  };
});

async function reply(address: string): Promise<Response> {
  const url = new URL(address, "http://face.test");
  const { pathname, searchParams } = url;
  if (pathname === "/api/session")
    return Response.json({
      needs_setup: false,
      account: { name: "Owner", role: "owner" },
    });
  if (pathname === "/api/search/choices") return server.choices();
  if (pathname === "/api/people") {
    const offset = Number(searchParams.get("offset"));
    const limit = Number(searchParams.get("limit"));
    return Response.json({
      total: server.named.length,
      people: server.named.slice(offset, offset + limit),
    });
  }
  if (pathname.startsWith("/api/people/")) {
    const id = Number(pathname.split("/").at(-1));
    const other = server.others.find((one) => one.id === id);
    return other ? Response.json(other) : new Response(null, { status: 404 });
  }
  if (pathname !== "/api/search") throw new TypeError("Failed to fetch");
  if (!searchParams.has("limit")) server.asked.push(url.search.slice(1));
  const answer = await server.find(searchParams);
  return answer instanceof Response ? answer : Response.json(answer);
}

async function open(query = "") {
  window.history.replaceState(null, "", `/search${query && `?${query}`}`);
  vi.stubGlobal("fetch", vi.fn(reply));
  render(<App />);
  await screen.findByRole("heading", { level: 1, name: text.search });
  await settle();
}

/** Until everything that was asked has been answered. */
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
}

const button = (name: string) => screen.getByRole("button", { name });
const link = (name: string) => screen.getByRole("link", { name });
const address = () => window.location.search.slice(1);
const headline = () => screen.getByRole("heading", { level: 2 }).textContent;
const shown = () =>
  screen
    .getAllByRole("img", { name: text.photoWithoutDate })
    .map((image) => image.getAttribute("src"));

/** The part of the form to choose people in, opened. */
function side(label: string) {
  const summary = screen.getByText(new RegExp(`^${label}: `));
  const details = summary.closest("details");
  if (!details) throw new Error("not found");
  details.open = true;
  return within(details);
}

const tick = (label: string, name: string) =>
  fireEvent.click(
    side(label).getByRole("checkbox", { name: text.withPhotos(name, 2) }),
  );

function set(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

async function search() {
  fireEvent.click(button(text.searchButton));
  await settle();
}

async function follow(name: string) {
  fireEvent.click(link(name));
  await settle();
}

async function goBack() {
  act(() => {
    window.history.back();
  });
  await settle();
}

test("without conditions it shows all photos", async () => {
  await open();
  expect(server.asked).toEqual([""]);
  expect(headline()).toBe(text.photosFound(2));
  expect(shown()).toEqual(["/api/photos/2/preview", "/api/photos/1/preview"]);
});

test("people, days and a place go into the address together", async () => {
  await open();
  tick(text.peopleInPhoto(), "Anna");
  tick(text.peopleInPhoto(), "Łukasz");
  tick(text.peopleNotInPhoto(), "Tom");
  set(text.firstDay, "2023-06-01");
  set(text.lastDay, "2023-08-31");
  set(text.country, "PL");
  set(text.town, String(KRAKOW));
  expect(server.asked).toHaveLength(1); // nothing happens before the button
  screen.getByText(text.notSearchedYet);

  await search();
  const query = `with=1&with=2&without=3&from=2023-06-01&to=2023-08-31&country=PL&town=${String(KRAKOW)}`;
  expect(address()).toBe(query);
  expect(server.asked).toEqual(["", query]);
  expect(screen.queryByText(text.notSearchedYet)).toBeNull();
  expect(button(text.searchButton)).toBeInTheDocument();
});

test("a search is opened again from its address", async () => {
  await open("with=1&without=3&from=2023-06-01&town=5");
  expect(server.asked).toEqual(["with=1&without=3&from=2023-06-01&town=5"]);
  const checked = (label: string) =>
    side(label)
      .getAllByRole("checkbox", { checked: true })
      .map((box) => box.closest("label")?.textContent);
  expect(checked(text.peopleInPhoto())).toEqual(["Anna (2)"]);
  expect(checked(text.peopleNotInPhoto())).toEqual(["Tom (2)"]);
  expect(screen.getByLabelText(text.firstDay)).toHaveValue("2023-06-01");
  expect(screen.getByLabelText(text.country)).toHaveValue("PL");
  expect(screen.getByLabelText(text.town)).toHaveDisplayValue("Gdynia (20)");
  expect(screen.queryByText(text.notSearchedYet)).toBeNull();
});

test("Back brings the search before this one back, also in the form", async () => {
  await open("with=1");
  tick(text.peopleInPhoto(), "Tom");
  await search();
  expect(address()).toBe("with=1&with=3");
  await goBack();
  expect(address()).toBe("with=1");
  expect(server.asked).toEqual(["with=1", "with=1&with=3", "with=1"]);
  const boxes = side(text.peopleInPhoto());
  expect(boxes.getByRole("checkbox", { name: /Tom/ })).not.toBeChecked();
});

test("searching for the same again asks again, but is no step for Back", async () => {
  await open("with=1");
  const steps = window.history.length;
  await search();
  expect(server.asked).toEqual(["with=1", "with=1"]);
  expect(window.history).toHaveLength(steps);
});

test("typing finds people, and Enter chooses the only one left", async () => {
  await open();
  const people = side(text.peopleInPhoto());
  const names = () =>
    people.queryAllByRole("checkbox").map((box) => box.closest("label"));
  const field = people.getByLabelText(text.findPerson);
  tick(text.peopleInPhoto(), "Anna");

  fireEvent.change(field, { target: { value: "x" } });
  expect(names()).toHaveLength(1); // Anna stays, because she is chosen
  people.getByText(text.peopleFound(0));
  expect(fireEvent.keyDown(field, { key: "Enter" })).toBe(false);

  fireEvent.change(field, { target: { value: "luk" } });
  people.getByText(text.peopleFound(1));
  expect(fireEvent.keyDown(field, { key: "Enter" })).toBe(false);
  expect(field).toHaveValue("");
  people.getByText(text.personChosen("Łukasz"));
  people.getByText(text.chosenPeople(text.peopleInPhoto(), ["Anna", "Łukasz"]));
  expect(server.asked).toHaveLength(1);
});

test("nobody can be in the photo and not in it", async () => {
  await open("with=1");
  tick(text.peopleNotInPhoto(), "Anna");
  await search();
  expect(address()).toBe("without=1");
});

test("more people than fit on one page of the server can be chosen", async () => {
  server.named = Array.from({ length: 230 }, (_, index) =>
    person(index + 1, `Person ${String(index + 1)}`),
  );
  await open();
  expect(side(text.peopleInPhoto()).getAllByRole("checkbox")).toHaveLength(230);
});

test("photos without a date or a place can be searched", async () => {
  await open("from=2023-06-01&country=PL");
  fireEvent.click(screen.getByRole("checkbox", { name: text.noDate(12) }));
  expect(screen.getByLabelText(text.firstDay)).toBeDisabled();
  set(text.country, "none");
  expect(screen.queryByLabelText(text.town)).toBeNull();
  await search();
  expect(address()).toBe("date=none&place=none");
  set(text.country, "no_town");
  await search();
  expect(address()).toBe("date=none&place=no_town");
});

test("countries have names", async () => {
  await open();
  const options = within(screen.getByLabelText(text.country))
    .getAllByRole("option")
    .map((option) => option.textContent);
  expect(options).toEqual([
    text.anyCountry,
    "Poland (120)",
    "France (4)",
    "No location (7)",
    "No town nearby (3)",
  ]);
});

test("says which other photos may fit, and shows them", async () => {
  server.find = () =>
    page(2, {
      left_out: [
        { date: "none", place: null, photos: 12, movies: 0 },
        { date: null, place: "no_town", photos: 1, movies: 0 },
        { date: "none", place: "none", photos: 5, movies: 0 },
      ],
    });
  await open("with=1&from=2023-06-01&country=PL&town=5");
  const lacks = ["no date", "no town nearby", "no date or location"];
  screen.getByText(/12 more photos fit, but have no date\./);
  screen.getByText(/1 more photo fits, but has no town nearby\./);
  const links = lacks.map((lack) =>
    link(`Show photos with ${lack}`).getAttribute("href"),
  );
  expect(links).toEqual([
    "/search?with=1&country=PL&town=5&date=none",
    "/search?with=1&from=2023-06-01&place=no_town",
    "/search?with=1&date=none&place=none",
  ]);
});

test("an empty result says what removing each condition would find", async () => {
  server.find = (query) =>
    page(query.has("with") ? 0 : query.has("from") ? 14 : 20);
  await open("with=1&from=2023-06-01&to=2023-06-30&country=PL&town=5");
  expect(headline()).toBe(text.nothingFound());
  screen.getByText(text.removeOne);
  link("Remove “from June 1, 2023 to June 30, 2023”: 0 photos");
  link("Remove “in Gdynia”: 0 photos");
  link("Remove “in Poland”: 0 photos");
  await follow("Remove “with Anna”: 14 photos");
  expect(address()).toBe("from=2023-06-01&to=2023-06-30&country=PL&town=5");
  expect(headline()).toBe(text.photosFound(14));
});

test("a link keeps the focus when its number of photos arrives", async () => {
  let release: () => void = () => undefined;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  server.find = (query) =>
    query.has("limit") ? gate.then(() => Response.json(page(4))) : page(0);
  await open("with=1");
  const way = link("Remove “with Anna”");
  way.focus();
  release();
  await settle();
  expect(link("Remove “with Anna”: 4 photos")).toBe(way);
  expect(way).toHaveFocus();
});

test("says when removing one condition is not enough", async () => {
  server.find = () => page(0);
  await open("with=1&without=3&place=none");
  screen.getByText(text.removeSeveral);
  link("Remove “without Tom”: 0 photos");
  await follow(text.newSearch);
  expect(address()).toBe("");
  expect(headline()).toBe(text.libraryEmpty);
});

test("says when a town has no photos any more", async () => {
  server.find = () => page(0);
  await open("town=99");
  screen.getByText(text.townHasNoPhotos);
  expect(screen.getByLabelText(text.town)).toHaveDisplayValue(
    text.townNotListed,
  );
});

test.each([
  [
    "with=1&with=8&without=9",
    refuse(404, { problem: "unknown_people", people: [8, 9] }),
    text.peopleGone(2),
    text.searchWithoutThem,
    "with=1",
  ],
  [
    "country=PL&town=99",
    refuse(404, { problem: "unknown_town", people: [] }),
    text.townGone,
    text.searchWithoutTown,
    "country=PL",
  ],
  [
    "with=1&with=3&without=1",
    refuse(422, { problem: "with_and_without", people: [1] }),
    text.withAndWithout(["Anna"]),
    text.onlyWithout(["Anna"]),
    "without=1&with=3",
  ],
  [
    "from=2023-06-02&to=2023-06-01",
    refuse(422, { problem: "dates_reversed", people: [] }),
    text.datesReversed,
    text.swapDates,
    "from=2023-06-01&to=2023-06-02",
  ],
  [
    "date=none&from=2023-06-02",
    refuse(422, { problem: "date_and_no_date", people: [] }),
    text.dateAndNoDate,
    text.onlyDates,
    "from=2023-06-02",
  ],
  [
    "place=none&country=PL",
    refuse(422, { problem: "place_and_no_place", people: [] }),
    text.placeAndNoPlace,
    text.onlyNoPlace,
    "place=none",
  ],
  [
    "with=1&after=nonsense",
    refuse(422, { problem: "wrong_page", people: [] }),
    text.wrongPage,
    text.firstPage,
    "with=1",
  ],
  [
    "with=1&with=x&from=never&colour=red",
    refuse(422, [
      { type: "int_parsing", loc: ["query", "with", 1], msg: "" },
      { type: "date_from_datetime_parsing", loc: ["query", "from"], msg: "" },
      { type: "extra_forbidden", loc: ["query", "colour"], msg: "" },
    ]),
    text.notUnderstood(["with", "from", "colour"]),
    text.searchWithoutPart,
    "with=1",
  ],
])(
  "%s is refused with a way out",
  async (query, answer, message, way, next) => {
    server.find = (asked) => (asked.toString() === query ? answer : page(2));
    await open(query);
    expect(headline()).toBe(message);
    link(text.newSearch);
    link(way).focus();
    await follow(way);
    expect(address()).toBe(next);
    expect(headline()).toBe(text.photosFound(2));
    // The link is gone, and the keyboard goes on at the result.
    expect(document.activeElement).toHaveTextContent(text.photosFound(2));
  },
);

test("says when there are too many people", async () => {
  server.find = () =>
    refuse(422, [{ type: "too_long", loc: ["query", "with"], msg: "" }]);
  await open("with=1");
  expect(headline()).toBe(text.tooManyPeople);
});

test("people who are hidden or have no name can be in an address", async () => {
  server.others = [person(7, "Ola"), person(8, null)];
  await open("with=7&with=8");
  screen.getByText(
    text.chosenPeople(text.peopleInPhoto(), ["Ola", text.personWithoutName]),
  );
  tick(text.peopleInPhoto(), "Ola");
  await search();
  expect(address()).toBe("with=8");
});

test("a late answer never replaces a newer one", async () => {
  let release: (answer: Response) => void = () => undefined;
  server.find = (query) =>
    query.get("with") === "1"
      ? new Promise<Response>((resolve) => {
          release = resolve;
        })
      : page(3);
  await open("with=2");
  tick(text.peopleInPhoto(), "Łukasz");
  tick(text.peopleInPhoto(), "Anna");
  await search();
  expect(screen.getByText(text.loading)).toBeInTheDocument();
  expect(headline()).toBe(text.photosFound(3)); // until the answer comes
  tick(text.peopleInPhoto(), "Anna");
  tick(text.peopleInPhoto(), "Tom");
  await search();
  release(Response.json(page(9)));
  await settle();
  expect(address()).toBe("with=3");
  expect(headline()).toBe(text.photosFound(3));
  expect(screen.queryByText(text.loading)).toBeNull();
});

test("reads each result aloud once, also when the number is the same", async () => {
  await open();
  const heading = screen.getByRole("heading", { level: 2 });
  expect(heading.closest("[role=status]")).not.toBeNull();
  tick(text.peopleInPhoto(), "Anna");
  expect(screen.getByRole("heading", { level: 2 })).toBe(heading);
  button(text.searchButton).focus();
  await search();
  expect(screen.getByRole("heading", { level: 2 })).not.toBe(heading);
  expect(button(text.searchButton)).toHaveFocus();
});

/** 130 photos. The number of the last photo on a page is enough to find the next one. */
function findPage(query: URLSearchParams) {
  const after = Number(query.get("after") ?? 131);
  const photos = Array.from({ length: Math.min(60, after - 1) }, (_, index) =>
    listed(after - 1 - index),
  );
  const last = photos.at(-1)?.id ?? 1;
  return page(130, { photos, next: last > 1 ? String(last) : null });
}

test("results have pages, and Back works between them", async () => {
  server.find = findPage;
  await open("with=1");
  screen.getByText(text.photoPage(1, 3));
  expect(button(text.newerPhotos)).toHaveAttribute("aria-disabled", "true");
  fireEvent.click(button(text.olderPhotos));
  fireEvent.click(button(text.olderPhotos)); // a double click goes one page further, not two
  await settle();
  expect(address()).toBe("with=1&after=71");
  screen.getByText(text.photoPage(2, 3));
  fireEvent.click(button(text.olderPhotos));
  await settle();
  screen.getByText(text.photoPage(3, 3));
  expect(shown()).toHaveLength(10);
  expect(button(text.olderPhotos)).toHaveAttribute("aria-disabled", "true");
  fireEvent.click(button(text.newerPhotos));
  await settle();
  expect(address()).toBe("with=1&after=71");
  screen.getByText(text.photoPage(2, 3));
  await goBack();
  screen.getByText(text.photoPage(3, 3));

  // Another search starts at its first page.
  tick(text.peopleInPhoto(), "Tom");
  await search();
  expect(address()).toBe("with=1&with=3");
});

test("a later page can be opened from its address", async () => {
  server.find = findPage;
  await open("with=1&after=71");
  expect(shown()[0]).toBe("/api/photos/70/preview");
  expect(screen.queryByText(/^Page /)).toBeNull(); // nobody knows which one it is
  fireEvent.click(button(text.firstPage));
  await settle();
  expect(address()).toBe("with=1");
  screen.getByText(text.photoPage(1, 3));
});

test("photos open in the viewer, which goes on across pages and comes back", async () => {
  const photosOf = (...ids: number[]) => ids.map(listed);
  const pages: Record<string, SearchPage> = {
    "": page(100, { photos: photosOf(9, 8), next: "none_8" }),
    none_8: page(100, { photos: photosOf(7, 6) }),
  };
  server.find = (query) => pages[query.get("after") ?? ""] ?? page(0);
  await open("with=1");
  fireEvent.click(button(text.olderPhotos));
  await settle();
  const before = server.asked.length;
  fireEvent.click(
    screen.getAllByRole("link", { name: text.photoWithoutDate })[0] as Element,
  );
  await settle();
  const at = () => window.location.pathname;
  expect(at()).toBe("/search/photos/7");
  expect(address()).toBe("with=1&after=none_8");

  // The page before this one is only asked for when someone gets to its border.
  expect(server.asked.slice(before)).toEqual(["with=1"]);
  fireEvent.keyDown(document.body, { key: "ArrowLeft" });
  await settle();
  expect(at()).toBe("/search/photos/8");
  fireEvent.keyDown(document.body, { key: "ArrowLeft" });
  await settle();
  fireEvent.keyDown(document.body, { key: "ArrowLeft" }); // there is nothing before the first
  await settle();
  expect(at()).toBe("/search/photos/9");
  for (const expected of [8, 7, 6, 6]) {
    fireEvent.keyDown(document.body, { key: "ArrowRight" });
    await settle();
    expect(at()).toBe(`/search/photos/${String(expected)}`);
  }

  fireEvent.keyDown(document.body, { key: "Escape" });
  await settle();
  expect(at()).toBe("/search");
  expect(address()).toBe("with=1&after=none_8");
  // Closing is no new search, and the way back to the first page is still known.
  expect(server.asked.slice(before)).toEqual(["with=1"]);
  screen.getByText(text.photoPage(2, 2));
});

test("can try again when the app cannot be reached", async () => {
  server.find = () => new Response(null, { status: 500 });
  server.choices = () => new Response(null, { status: 500 });
  await open("with=1");
  expect(screen.getByRole("alert")).toHaveTextContent(text.serverProblem);
  server.find = () => page(2);
  server.choices = () => Response.json(choices);
  fireEvent.click(button(text.tryAgain));
  await settle();
  expect(screen.queryByRole("alert")).toBeNull();
  expect(headline()).toBe(text.photosFound(2));
  button(text.searchButton);
});

test("shows results even when the choices cannot be loaded", async () => {
  server.choices = () => new Response(null, { status: 500 });
  await open("with=1");
  expect(headline()).toBe(text.photosFound(2));
  expect(screen.getByRole("alert")).toHaveTextContent(text.choicesProblem);
  server.choices = () => Response.json(choices);
  fireEvent.click(button(text.tryAgain));
  await settle();
  button(text.searchButton);
});

test("explains that people need names first", async () => {
  server.named = [];
  await open();
  side(text.peopleInPhoto()).getByText(text.nobodyNamed);
});

test("returns to the login page when the login has ended", async () => {
  server.find = () => new Response(null, { status: 401 });
  window.history.replaceState(null, "", "/search?with=1");
  vi.stubGlobal("fetch", vi.fn(reply));
  render(<App />);
  await screen.findByRole("heading", { name: text.loginTitle });
});

test("on a small screen, a search closes the form and says what was searched", async () => {
  await open();
  // The styles only use this on small screens, where it hides the form.
  const isClosed = () => document.querySelector(".search-form.closed") !== null;
  const change = () => button(text.changeSearch);
  expect(isClosed()).toBe(false);
  expect(screen.queryByRole("button", { name: text.changeSearch })).toBeNull();
  tick(text.peopleInPhoto(), "Anna");
  tick(text.peopleInPhoto(), "Tom");
  await search();
  expect(isClosed()).toBe(true);
  expect(change()).toHaveAttribute("aria-expanded", "false");
  screen.getByText(text.searchedFor(["with Anna", "with Tom"]));

  fireEvent.click(change());
  expect(isClosed()).toBe(false);
  expect(change()).toHaveAttribute("aria-expanded", "true");
  await search(); // the same again
  expect(isClosed()).toBe(true);

  fireEvent.click(change());
  fireEvent.click(button(text.newSearch));
  await settle();
  expect(address()).toBe("");
  expect(isClosed()).toBe(false);
});

/** A library with these many movies among its photos. */
const withMovies = (movies: number) => () =>
  Response.json({ ...choices, movies });
const radio = (name: string) => screen.getByRole("radio", { name });

test("M8: only photos or only movies can be searched, with other conditions", async () => {
  server.choices = withMovies(30);
  await open("with=1");
  const group = screen.getByRole("group", { name: text.photosOrMovies });
  expect(within(group).getAllByRole("radio")).toHaveLength(3);
  expect(radio("Photos and movies")).toBeChecked();
  fireEvent.click(radio("Only movies"));
  screen.getByText(text.notSearchedYet);
  await search();
  expect(address()).toBe("with=1&kind=movie");
  expect(server.asked.at(-1)).toBe("with=1&kind=movie");
  screen.getByText("Movies with Anna");

  fireEvent.click(radio("Only photos"));
  await search();
  expect(address()).toBe("with=1&kind=photo");
  await goBack();
  expect(radio("Only movies")).toBeChecked();
  fireEvent.click(radio("Photos and movies"));
  await search();
  expect(address()).toBe("with=1");
  screen.getByText("Photos and movies with Anna");
});

test("M8: a search for only movies is opened again from its address", async () => {
  server.choices = withMovies(30);
  await open("kind=movie");
  expect(server.asked).toEqual(["kind=movie"]);
  expect(radio("Only movies")).toBeChecked();
  expect(screen.queryByText(text.notSearchedYet)).toBeNull();
});

test("M8: without movies, there is no choice, unless the address asks for them", async () => {
  await open();
  expect(screen.queryByRole("radio")).toBeNull();
  cleanup();
  await open("kind=movie");
  expect(radio("Only movies")).toBeChecked();
});

test("M8: when nothing is found, only movies is one of the reasons", async () => {
  server.choices = withMovies(30);
  server.find = (query) => {
    if (!query.has("kind")) return page(5);
    return query.has("with") ? page(0) : page(30, { movies: 30 });
  };
  await open("with=1&kind=movie");
  expect(headline()).toBe("No movies fit this search.");
  link("Remove “with Anna”: 30 movies");
  await follow("Remove “only movies”: 5 photos");
  expect(address()).toBe("with=1");
});

test("M7: movies are counted apart from photos, and show their length", async () => {
  const movie = { ...listed(3), kind: "movie", length_ms: 65_000 } as const;
  server.find = () =>
    page(12, {
      ...{ photos: [movie, listed(2)], movies: 3 },
      left_out: [{ date: "none", place: null, photos: 3, movies: 1 }],
    });
  await open("from=2023-06-01");
  expect(headline()).toBe("9 photos and 3 movies");
  link("Movie without a date, 1 minute and 5 seconds long");
  screen.getByText(/3 more photos and movies fit, but have no date\./);
  link("Show photos and movies with no date");
});

test("a moment in the address belongs to the open movie, not to the search", async () => {
  await open("with=1&at=12000");
  expect(server.asked).toEqual(["with=1"]);
});
