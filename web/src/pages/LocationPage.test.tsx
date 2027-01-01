import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type { Area, Circle, MapPlaces } from "../api";
import { App } from "../App";
import { lookAt } from "../map/view";
import { text } from "../text";

const KRAKOW = { x: 0.5554, y: 0.3388 };
const LISBON = { x: 0.4746, y: 0.3819 };
const around = ({ x, y }: { x: number; y: number }): Area => ({
  left: x - 0.001,
  top: y - 0.001,
  right: x + 0.001,
  bottom: y + 0.001,
});

const circle = (more: Partial<Circle>): Circle => ({
  ...{ column: 71, row: 43, ...KRAKOW },
  ...{ photos: 120, movies: 0, photo_id: 7, town: "Kraków", ...more },
});

const all: MapPlaces = {
  photos: 125,
  movies: 0,
  area: { left: 0.47, top: 0.33, right: 0.56, bottom: 0.39 },
  without_location: 5,
  movies_without_location: 0,
  without_town: 1,
  without_town_area: around({ x: 0.4, y: 0.4 }),
  countries: [
    {
      ...{ code: "PL", photos: 120, movies: 0, area: around(KRAKOW) },
      towns: [
        { id: 3, name: "Kraków", photos: 120, movies: 0, area: around(KRAKOW) },
      ],
    },
    {
      ...{ code: "PT", photos: 4, movies: 0, area: around(LISBON) },
      towns: [
        { id: 4, name: "Lisbon", photos: 4, movies: 0, area: around(LISBON) },
      ],
    },
  ],
};

/** What the server has. A test can change it at any time. */
let server: {
  places: MapPlaces;
  circles: Circle[];
  part: () => Response | undefined;
  photos: (query: URLSearchParams) => Response;
  /** Of one photo. */
  details?: object;
  /** Requests for a part of the map, for photos, and for the other addresses. */
  parts: URLSearchParams[];
  asked: string[];
};

const photos = (total: number, more: object = {}) =>
  Response.json({
    photos: Array.from({ length: Math.min(total, 60) }, (_, index) => ({
      ...{ id: total - index, taken_at: null, copies: 0 },
      ...{ kind: "photo", length_ms: null },
    })),
    ...{ next: null, total, movies: 0, left_out: [], ...more },
  });

function reply(address: string): Response {
  const { pathname, searchParams } = new URL(address, "http://face.test");
  if (pathname === "/api/session")
    return Response.json({
      needs_setup: false,
      account: { name: "Eve", role: "family" },
    });
  if (pathname === "/api/questions")
    return Response.json({ open: 0, questions: [] });
  if (pathname === "/api/map/places") return Response.json(server.places);
  if (pathname === "/api/map") {
    server.parts.push(searchParams);
    return (
      server.part() ?? Response.json({ circles: server.circles, towns: [] })
    );
  }
  if (pathname === "/api/map/photos" || pathname === "/api/search") {
    server.asked.push(`${pathname}?${searchParams.toString()}`);
    return server.photos(searchParams);
  }
  if (pathname === "/api/photos/5" && server.details)
    return Response.json(server.details);
  return new Response(null, { status: 404 });
}

beforeEach(() => {
  server = {
    places: all,
    circles: [
      circle({}),
      circle({ ...LISBON, column: 60, photos: 1, town: "Lisbon" }),
    ],
    part: () => undefined,
    // Only circles come with the name of their town.
    photos: (query) => photos(2, query.has("zoom") ? { town: "Kraków" } : {}),
    ...{ parts: [], asked: [] },
  };
  vi.stubGlobal("fetch", (address: string) => Promise.resolve(reply(address)));
  // The test environment has no layout, and the map needs a size.
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(800);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(500);
});

async function open(address = "/location", state: unknown = null) {
  window.history.replaceState(state, "", address);
  render(<App />);
  await screen.findByRole("heading", { level: 1, name: text.location });
  return screen.findByRole("group", { name: text.map() });
}

const onMap = (photos: number, town: string | null) =>
  screen.findByRole("button", { name: text.photosNear(photos, town) });
const lastPart = () => Object.fromEntries(server.parts.at(-1) ?? []);
const placeOf = (element: HTMLElement) => element.style.translate;
/** Longer than the page waits before it asks the server or writes the history. */
const quiet = () =>
  act(() => new Promise((resolve) => setTimeout(resolve, 600)));

test("photos are buttons with a number and a place", async () => {
  await open();
  const krakow = await onMap(120, "Kraków");
  expect(within(krakow).getByText("120")).toBeInTheDocument();
  expect(krakow.querySelector("img")).toHaveAttribute(
    "src",
    "/api/photos/7/preview",
  );
  expect(krakow).toHaveAccessibleName("120 photos near Kraków");
  expect(await onMap(1, "Lisbon")).toHaveAccessibleName("1 photo near Lisbon");
  expect(screen.getByText(text.photosHere(121))).toBeInTheDocument();
  expect(screen.getByRole("link", { name: text.location })).toHaveAttribute(
    "aria-current",
    "page",
  );
});

test("a circle shows its photos below the map", async () => {
  await open();
  fireEvent.click(await onMap(120, "Kraków"));
  const title = await screen.findByRole("heading", {
    ...{ level: 2, name: text.photosNear(2, "Kraków") },
  });
  await vi.waitFor(() => {
    expect(title.closest("[role=status]")).toHaveFocus();
  });
  const { zoom } = lastPart();
  expect(server.asked).toEqual([
    `/api/map/photos?zoom=${String(zoom)}&column=71&row=43`,
  ]);
  expect(await onMap(120, "Kraków")).toHaveAttribute("aria-current", "true");
  expect(
    screen.getAllByRole("img", { name: text.photoWithoutDate }),
  ).toHaveLength(2);
  // The address says nothing about where that is.
  expect(window.location.pathname + window.location.search).toBe("/location");
  expect(window.history.state).toMatchObject({
    usr: { circle: { column: 71, row: 43 } },
  });

  fireEvent.click(await onMap(1, "Lisbon"));
  await quiet();
  expect(server.asked).toHaveLength(2);
  act(() => {
    window.history.back();
  });
  await vi.waitFor(() => {
    expect(server.asked).toHaveLength(3);
  });
  expect(server.asked[2]).toBe(server.asked[0]);
});

test("the place of a photo leads to its circle on the map", async () => {
  // The photo is in another square of the circle than most of its photos.
  const { view, circle: asked } = lookAt(KRAKOW);
  server.circles = [circle({ column: asked.column + 1, row: asked.row })];
  server.photos = () =>
    photos(2, { town: "Kraków", column: asked.column + 1, row: asked.row });
  server.details = {
    ...{ id: 5, width: 4, height: 3, taken_at: null, spot: KRAKOW },
    ...{ place: { town: "Kraków", city: null, country: "PL" } },
    ...{ files: [], faces: [], shown: true, copies: [], different: [] },
  };
  await open("/location/photos/5");
  const dialog = await screen.findByRole("dialog");
  const name = text.near(["Kraków", "Poland"]);
  fireEvent.click(await within(dialog).findByRole("link", { name }));

  await screen.findByRole("heading", { name: text.photosNear(2, "Kraków") });
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(window.location.pathname + window.location.search).toBe("/location");
  const { zoom, column, row } = asked;
  expect(server.asked).toEqual([
    `/api/map/photos?zoom=${String(zoom)}&column=${String(column)}&row=${String(row)}`,
  ]);
  const krakow = await onMap(120, "Kraków");
  await vi.waitFor(() => {
    expect(krakow).toHaveAttribute("aria-current", "true");
  });
  expect(lastPart()).toMatchObject({ zoom: String(view.zoom) });
  expect(placeOf(krakow)).toBe("400px 250px"); // the middle
  // The top of the page, with the map, and not the photos below it.
  expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
});

test("a photo opens in the viewer, and closing it leads back", async () => {
  await open();
  fireEvent.click(await onMap(120, "Kraków"));
  await screen.findByRole("heading", { level: 2 });
  const [first] = document.querySelectorAll(".photo-grid a");
  fireEvent.click(first as Element);
  expect(window.location.pathname).toBe("/location/photos/2");
  const dialog = await screen.findByRole("dialog");
  expect(
    within(dialog).getByRole("button", { name: text.nextPhoto }),
  ).toHaveAttribute("aria-disabled", "false");
  fireEvent.click(within(dialog).getByRole("button", { name: text.close }));
  await vi.waitFor(() => {
    expect(window.location.pathname).toBe("/location");
  });
  expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Kraków");
  expect(server.asked).toHaveLength(1);
});

test("the address of a photo opens without a place", async () => {
  await open("/location/photos/5");
  const dialog = await screen.findByRole("dialog");
  for (const name of [text.previousPhoto, text.nextPhoto])
    expect(within(dialog).getByRole("button", { name })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
});

test("later pages of a circle", async () => {
  server.photos = (query) =>
    query.has("after")
      ? photos(1, { total: 61, town: "Kraków" })
      : photos(60, { total: 61, town: "Kraków", next: "none_1" });
  await open();
  fireEvent.click(await onMap(120, "Kraków"));
  expect(await screen.findByText(text.photoPage(1, 2))).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: text.olderPhotos }));
  expect(await screen.findByText(text.photoPage(2, 2))).toBeInTheDocument();
  expect(server.asked.at(-1)).toMatch(/row=43&after=none_1$/);
  fireEvent.click(screen.getByRole("button", { name: text.newerPhotos }));
  expect(await screen.findByText(text.photoPage(1, 2))).toBeInTheDocument();
});

test("countries and towns are an equal way to the same photos", async () => {
  await open();
  const list = screen.getByText(text.countriesAndTowns).closest("details");
  const link = (name: string) =>
    within(list as HTMLElement).getByRole("link", { name, hidden: true });
  fireEvent.click(link(text.withPhotos("Poland", 120)));
  expect(
    await screen.findByRole("heading", { name: text.photosIn(2, "Poland") }),
  ).toBeInTheDocument();
  expect(window.location.search).toBe("?country=PL");
  expect(link(text.withPhotos("Poland", 120))).toHaveAttribute(
    "aria-current",
    "true",
  );
  // Its photos are in the middle of the map.
  expect(placeOf(await onMap(120, "Kraków"))).toBe("400px 250px");

  // The same place again leads to its photos too, without asking for them.
  const poland = link(text.withPhotos("Poland", 120));
  poland.focus();
  fireEvent.click(poland);
  expect(
    screen.getByRole("heading", { level: 2 }).closest("[role=status]"),
  ).toHaveFocus();

  fireEvent.click(link(text.withPhotos("Lisbon", 4)));
  expect(
    await screen.findByRole("heading", { name: text.photosNear(2, "Lisbon") }),
  ).toBeInTheDocument();
  fireEvent.click(link(text.noTown.no_town(1)));
  await screen.findByRole("heading", { name: text.noTown.no_town(2) });
  fireEvent.click(link(text.noTown.none(5)));
  await screen.findByRole("heading", { name: text.noTown.none(2) });
  expect(server.asked).toEqual([
    "/api/search?country=PL",
    "/api/search?town=4",
    "/api/search?place=no_town",
    "/api/search?place=none",
  ]);
});

test("a place that is gone says so", async () => {
  server.photos = () =>
    Response.json({ detail: { problem: "unknown_town" } }, { status: 404 });
  await open("/location?town=99");
  expect(await screen.findByText(text.placeIsEmpty)).toBeInTheDocument();
});

test("zooming with the buttons, and back to all photos", async () => {
  await open();
  await onMap(120, "Kraków");
  const zoom = Number(lastPart().zoom);
  const button = (name: string) => screen.getByRole("button", { name });
  fireEvent.click(button(text.zoomIn));
  await vi.waitFor(() => {
    expect(Number(lastPart().zoom)).toBe(zoom + 1);
  });
  fireEvent.click(button(text.showAllOnMap));
  await vi.waitFor(() => {
    expect(Number(lastPart().zoom)).toBe(zoom);
  });
  for (let i = 0; i < 9; i++) fireEvent.click(button(text.zoomOut));
  expect(button(text.zoomOut)).toHaveAttribute("aria-disabled", "true");
  for (let i = 0; i < 15; i++) fireEvent.click(button(text.zoomIn));
  expect(button(text.zoomIn)).toHaveAttribute("aria-disabled", "true");
});

test("moving and zooming with the keyboard", async () => {
  const map = await open("/location?country=PL");
  const krakow = await onMap(120, "Kraków");
  expect(placeOf(krakow)).toBe("400px 250px");
  fireEvent.keyDown(map, { key: "ArrowRight" });
  fireEvent.keyDown(map, { key: "ArrowUp" });
  expect(placeOf(krakow)).toBe("320px 330px");
  // Not when the browser is meant.
  fireEvent.keyDown(map, { key: "ArrowLeft", altKey: true });
  fireEvent.keyDown(map, { key: "x" });
  expect(placeOf(krakow)).toBe("320px 330px");
  fireEvent.keyDown(map, { key: "-" });
  expect(placeOf(krakow)).toBe("360px 290px");
  fireEvent.keyDown(map, { key: "+" });
  expect(placeOf(krakow)).toBe("320px 330px");
});

test("the keyboard stays on the map when its circle is gone", async () => {
  const map = await open("/location?country=PL");
  const krakow = await onMap(120, "Kraków");
  krakow.focus();
  for (let i = 0; i < 6; i++) fireEvent.keyDown(krakow, { key: "ArrowRight" });
  expect(krakow).not.toBeInTheDocument();
  expect(map).toHaveFocus();
});

const pointer = (type: string, at: [number, number], more: object = {}) =>
  new MouseEvent(type, {
    ...{ bubbles: true, clientX: at[0], clientY: at[1], buttons: 1 },
    ...more,
  });
function fire(target: EventTarget, event: Event, finger = 1, kind = "mouse") {
  // The test environment has no events for pointers of its own.
  Object.assign(event, { pointerId: finger, pointerType: kind });
  fireEvent(target as Element, event);
}

test("dragging moves the map, and does not open what is under the mouse", async () => {
  await open("/location?country=PL");
  await screen.findByRole("heading", { level: 2 });
  const krakow = await onMap(120, "Kraków");
  fire(krakow, pointer("pointerdown", [400, 250]));
  fire(window, pointer("pointermove", [403, 250]));
  expect(placeOf(krakow)).toBe("400px 250px"); // a hand is never quite still
  fire(window, pointer("pointermove", [450, 230]));
  fire(window, pointer("pointerup", [450, 230]));
  expect(placeOf(krakow)).toBe("450px 230px");
  fireEvent(krakow, pointer("click", [450, 230], { detail: 1 }));
  await quiet();
  expect(server.asked).toHaveLength(1);
  // The next click counts again.
  fire(krakow, pointer("pointerdown", [450, 230]));
  fire(window, pointer("pointerup", [450, 230]));
  fireEvent(krakow, pointer("click", [450, 230], { detail: 1 }));
  await quiet();
  expect(server.asked).toHaveLength(2);
});

test("two fingers zoom, and the map stays under them", async () => {
  const map = await open("/location?country=PL");
  const krakow = await onMap(120, "Kraków");
  fire(map, pointer("pointerdown", [350, 250]), 1, "touch");
  fire(map, pointer("pointerdown", [450, 250]), 2, "touch");
  fire(window, pointer("pointermove", [300, 250]), 1, "touch");
  fire(window, pointer("pointermove", [500, 250]), 2, "touch");
  expect(placeOf(krakow)).toBe("400px 250px");
  await vi.waitFor(() => {
    expect(lastPart().zoom).toBe("10");
  });
});

test("the wheel and a trackpad zoom at the mouse", async () => {
  const map = await open("/location?country=PL");
  await onMap(120, "Kraków");
  const turn = new WheelEvent("wheel", {
    ...{ deltaY: -250, clientX: 400, clientY: 250 },
    ...{ bubbles: true, cancelable: true },
  });
  fireEvent(map, turn);
  expect(turn.defaultPrevented).toBe(true); // the page must not scroll
  await vi.waitFor(() => {
    expect(lastPart().zoom).toBe("10");
  });
  // How Safari on a Mac says it.
  const gesture = (type: string, scale: number) =>
    Object.assign(new Event(type, { bubbles: true, cancelable: true }), {
      ...{ scale, clientX: 400, clientY: 250 },
    });
  fireEvent(map, gesture("gesturestart", 1));
  fireEvent(map, gesture("gesturechange", 1.5));
  fireEvent(map, gesture("gesturechange", 2));
  await vi.waitFor(() => {
    expect(lastPart().zoom).toBe("11");
  });
});

test("the map is where it was after reloading", async () => {
  const map = await open("/location?country=PL");
  await onMap(120, "Kraków");
  fireEvent.keyDown(map, { key: "ArrowRight" });
  await quiet();
  expect(window.location.search).toBe("?country=PL");
  const state: unknown = window.history.state;
  document.body.replaceChildren();
  await open("/location?country=PL", state);
  expect(placeOf(await onMap(120, "Kraków"))).toBe("320px 250px");
});

test("a small movement asks the server for nothing", async () => {
  const map = await open("/location?country=PL");
  await onMap(120, "Kraków");
  const before = server.parts.length;
  fireEvent.keyDown(map, { key: "ArrowRight" });
  await quiet();
  expect(server.parts).toHaveLength(before);
  for (let i = 0; i < 6; i++) fireEvent.keyDown(map, { key: "ArrowRight" });
  await quiet();
  expect(server.parts).toHaveLength(before + 1);
});

test("photos without a location are counted and can be seen", async () => {
  await open();
  expect(screen.getByText(new RegExp(text.notOnMap(5)))).toBeInTheDocument();
  fireEvent.click(screen.getByRole("link", { name: text.showNotOnMap() }));
  await screen.findByRole("heading", { name: text.noTown.none(2) });
  expect(server.asked).toEqual(["/api/search?place=none"]);
});

test("a library without locations explains the empty map", async () => {
  server.places = {
    ...{ photos: 0, movies: 0, area: null },
    ...{ without_location: 5, movies_without_location: 0 },
    ...{ without_town: 0, without_town_area: null, countries: [] },
  };
  server.circles = [];
  await open();
  expect(screen.getByText(text.noPhotosOnMap())).toBeInTheDocument();
  expect(await screen.findByText(text.photosHere(0))).toBeInTheDocument();
});

test("when the server does not answer, the map can ask again", async () => {
  server.part = () => new Response(null, { status: 500 });
  await open();
  const problem = await screen.findByRole("alert");
  expect(problem).toHaveTextContent(text.serverProblem);
  server.part = () => undefined;
  fireEvent.click(within(problem).getByRole("button", { name: text.tryAgain }));
  await onMap(120, "Kraków");
  expect(screen.queryByRole("alert")).not.toBeInTheDocument();
});

test("someone who was logged out gets the login page", async () => {
  server.part = () => new Response(null, { status: 401 });
  await open();
  await screen.findByRole("heading", { name: text.loginTitle });
});

test("a link leads past the map", async () => {
  await open();
  fireEvent.click(screen.getByRole("link", { name: text.skipMap }));
  expect(document.activeElement).toHaveTextContent(text.countriesAndTowns);
  expect(window.location.hash).toBe("");
});
