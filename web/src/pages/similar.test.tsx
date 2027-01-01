import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type { ExamplePhoto, FaceDetails, SimilarToFace } from "../api";
import { App } from "../App";
import { LARGEST } from "../parts/photoFiles";
import { text } from "../text";

const NO_MOMENT = { seen_from_ms: null, seen_at_ms: null, seen_to_ms: null };

const page = (ids: number[], more: Partial<SimilarToFace> = {}) => ({
  photos: ids.map((id) => ({
    ...{ id, taken_at: null, copies: 0, face_id: id * 10 },
    ...{ kind: "photo", length_ms: null, ...NO_MOMENT },
    person: id === 8 ? { id: 7, name: "Anna" } : null,
  })),
  ...{ next: null, total: ids.length, ruled_out: 0 },
  ...{ movies: 0, ruled_out_movies: 0, ...NO_MOMENT },
  ...more,
});

const VECTOR = 0.123456;
const face = (number: number) => ({
  ...{ left: 0.2 * number, top: 0.1, right: 0.2 * number + 0.1, bottom: 0.3 },
  vector: [VECTOR + number, 0],
  person: null as ExamplePhoto["faces"][number]["person"],
});
const PREVIEW = "cHJldmlldw==";
const example = (faces: number): ExamplePhoto => ({
  ...{ model: "sface", width: 400, height: 300, preview: PREVIEW },
  faces: Array.from({ length: faces }, (_, index) => face(index)),
});

/** The people that Face recognises in a photo, from left to right. */
const recognised = (...people: (typeof person | null)[]): ExamplePhoto => ({
  ...example(0),
  faces: people.map((person, index) => ({ ...face(index), person })),
});

const person = { id: 7, name: "Anna" };
const position = { left: 0.1, top: 0.1, right: 0.2, bottom: 0.2 };
const facesInViewer: FaceDetails[] = [
  { id: 15, ...position, ...NO_MOMENT, person },
  { id: 16, ...position, ...NO_MOMENT, person: null },
];

const tom = {
  ...{ id: 2, name: "Tom", hidden: false, faces: 1, photos: 1, movies: 0 },
  ...{ face_id: 200, face_chosen: false },
};

type Reply = Response | Promise<Response> | object;

/** What the server has. A test can change it at any time. */
let server: {
  look: (file: unknown) => Reply;
  find: (after: string | null) => Reply;
  upload: () => Response;
  asked: { method: string; address: string; body: unknown }[];
  signals: AbortSignal[];
  /** Who the example is. */
  who: {
    person: { id: number; name: string | null } | null;
    confirmed: boolean;
  };
};

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  server = {
    look: () => example(1),
    find: () => page([9, 8]),
    upload: () => Response.json({ id: 1, already_there: false }),
    asked: [],
    signals: [],
    who: { person: null, confirmed: false },
  };
});

async function reply(address: string, options?: RequestInit) {
  const url = new URL(address, "http://face.test");
  const { pathname, searchParams } = url;
  const answer = async (value: Reply) => {
    const found = await value;
    return found instanceof Response ? found : Response.json(found);
  };
  if (pathname === "/api/session")
    return Response.json({
      needs_setup: false,
      account: { name: "Owner", role: "owner" },
    });
  if (/^\/api\/photos\/\d+$/.test(pathname))
    return Response.json({
      ...{ id: 9, kind: "photo", length_ms: null, width: 4, height: 3 },
      ...{ taken_at: null, spot: null },
      ...{ place: null, files: [], faces: facesInViewer },
      ...{ shown: true, copies: [], different: [] },
    });
  if (/^\/api\/faces\/\d+$/.test(pathname))
    return Response.json({ id: 15, photo_id: 3, ...server.who });
  if (pathname === "/api/people" && options?.method !== "POST")
    return Response.json({ total: 1, people: [tom] });
  if (pathname.startsWith("/api/people")) {
    const change = JSON.parse(options?.body as string) as { name?: string };
    server.asked.push({ method: "POST", address, body: change });
    const name = change.name ?? "Tom";
    server.who = { person: { id: 2, name }, confirmed: true };
    return Response.json({ ...tom, name, answers: [5] });
  }
  if (pathname === "/api/faces/undo") {
    server.who = { person: null, confirmed: false };
    return new Response(null, { status: 204 });
  }
  const body = options?.body;
  const isExample = pathname === "/api/search/example";
  if (!isExample && !/similar$|uploads$/.test(pathname))
    return new Response(null, { status: 500 });
  server.asked.push({
    method: options?.method ?? "GET",
    address,
    body: typeof body === "string" ? (JSON.parse(body) as unknown) : body,
  });
  if (pathname === "/api/uploads") return server.upload();
  if (isExample) {
    if (options?.signal) server.signals.push(options.signal);
    return answer(server.look(body));
  }
  const after =
    typeof body === "string"
      ? (JSON.parse(body) as { after?: string }).after
      : searchParams.get("after");
  return answer(server.find(after ?? null));
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
}

async function open(address: string) {
  window.history.replaceState(null, "", address);
  vi.stubGlobal("fetch", vi.fn(reply));
  const shown = render(<App />);
  await screen.findByRole("heading", { level: 1 });
  await settle();
  return shown;
}

const refuse = (status: number, problem: string) =>
  Response.json({ detail: { problem, people: [] } }, { status });
const at = () => window.location.pathname + window.location.search;
const headline = () => screen.getByRole("heading", { level: 2 }).textContent;
const button = (name: string) => screen.getByRole("button", { name });
const photoLinks = () =>
  screen.getAllByRole("link", { name: text.photoWithoutDate });
const file = (name = "cousin-in-the-garden.jpg") => new File(["photo"], name);

async function click(element: HTMLElement | undefined) {
  if (!element) throw new Error("not found");
  fireEvent.click(element);
  await settle();
}

async function choose(chosen: File) {
  fireEvent.change(screen.getByLabelText(text.chooseExample), {
    target: { files: [chosen] },
  });
  await settle();
}

// A face in the library

test("a face in the viewer leads to photos with similar faces", async () => {
  await open("/search/face/12");
  await click(photoLinks()[0]);
  expect(at()).toBe("/search/face/12/photos/9");
  const links = screen.getAllByRole("link", { name: text.findSimilar });
  expect(links.map((link) => link.getAttribute("href"))).toEqual([
    "/search/face/15",
    "/search/face/16", // also without a person
  ]);
  await click(links[1]);
  expect(at()).toBe("/search/face/16");
  expect(server.asked.at(-1)?.address).toBe("/api/search/similar?face=16");
  expect(screen.queryByRole("dialog")).toBeNull();
  const title = screen.getByRole("heading", { level: 1 });
  expect(title).toHaveTextContent(text.similarFaces);
  expect(title).toHaveFocus();
  expect(document.title).toBe(text.pageTitle(text.similarFaces));
});

test("the search from a face is opened again from its address", async () => {
  server.find = (after) =>
    after === "0.7_8"
      ? page([7], { total: 61, photo_id: 5 })
      : page([9, 8], { total: 61, next: "0.7_8", photo_id: 5, ruled_out: 2 });
  await open("/search/face/12");
  expect(headline()).toBe(text.similarFound(61));
  screen.getByText(text.onlySimilar);
  screen.getByText(text.ruledOut(2));
  expect(screen.getByAltText(text.exampleFace)).toHaveAttribute(
    "src",
    "/api/faces/12/picture",
  );
  expect(
    screen.getByRole("link", { name: text.photoOfExample }),
  ).toHaveAttribute("href", "/photos/5");

  await click(button(text.olderPhotos));
  expect(at()).toBe("/search/face/12?after=0.7_8");
  screen.getByText(text.photoPage(2, 2));
  // The viewer goes on across pages.
  await click(photoLinks()[0]);
  fireEvent.keyDown(document.body, { key: "ArrowLeft" });
  await settle();
  expect(at()).toBe("/search/face/12/photos/8?after=0.7_8");
  fireEvent.keyDown(document.body, { key: "Escape" });
  await settle();
  expect(at()).toBe("/search/face/12?after=0.7_8");
  await click(button(text.newerPhotos));
  expect(at()).toBe("/search/face/12");
});

test("a later page opened from its address has a way to the first", async () => {
  await open("/search/face/12?after=0.7_8");
  expect(server.asked[0]?.address).toBe(
    "/api/search/similar?face=12&after=0.7_8",
  );
  await click(button(text.firstPage));
  expect(at()).toBe("/search/face/12");
});

test("says why there is nothing", async () => {
  server.find = () => page([]);
  await open("/search/face/12");
  expect(headline()).toBe(text.similarFound(0));
  screen.getByText(text.nothingSimilar);
});

test.each([
  [404, "unknown_face"],
  [409, "face_not_ready"],
  [422, "wrong_page"],
])("%i %s gets a sentence", async (status, problem) => {
  server.find = (after) =>
    after === null && problem === "wrong_page"
      ? page([9])
      : refuse(status, problem);
  await open("/search/face/12?after=x");
  expect(headline()).toBe(text.similarProblems[problem]);
  button(text.firstPage).focus();
  await click(button(text.firstPage));
  if (problem !== "wrong_page") return;
  expect(headline()).toBe(text.similarFound(1));
  expect(document.activeElement).toHaveTextContent(text.similarFound(1));
});

test("can try again when the app cannot be reached", async () => {
  server.find = () => new Response(null, { status: 500 });
  await open("/search/face/12");
  expect(screen.getByRole("alert")).toHaveTextContent(text.serverProblem);
  server.find = () => page([9]);
  await click(button(text.tryAgain));
  expect(headline()).toBe(text.similarFound(1));
});

test("an address that makes no sense is not found", async () => {
  await open("/search/face/anna");
  screen.getByRole("heading", { name: text.notFoundTitle });
  expect(server.asked).toEqual([]);
});

test("the title is the one of the new page, and not of the one before", async () => {
  await open("/search/example/photos/9");
  await click(screen.getAllByRole("link", { name: text.findSimilar })[0]);
  expect(document.title).toBe(text.pageTitle(text.similarFaces));
});

// A photo from outside

test("the search page leads to the search with a photo", async () => {
  await open("/search");
  await click(screen.getByRole("link", { name: text.searchWithPhoto }));
  expect(at()).toBe("/search/example");
});

test("a photo with one face is searched at once", async () => {
  await open("/search/example");
  await choose(file());
  screen.getByText(text.facesInExample(1));
  expect(screen.getByAltText(text.examplePhoto)).toHaveAttribute(
    "src",
    `data:image/jpeg;base64,${PREVIEW}`,
  );
  expect(server.asked.map(({ method, address }) => [method, address])).toEqual([
    ["POST", "/api/search/example"],
    ["POST", "/api/search/similar"],
  ]);
  expect(server.asked[1]?.body).toEqual({
    model: "sface",
    vector: [VECTOR, 0],
  });
  expect(headline()).toBe(text.similarFound(2));
  screen.getByText(text.onlySimilar);
});

test("someone chooses between several faces", async () => {
  server.look = () => example(3);
  await open("/search/example");
  await choose(file());
  screen.getByText(text.facesInExample(3));
  expect(server.asked).toHaveLength(1); // nothing is guessed
  expect(document.querySelectorAll(".outline")).toHaveLength(3);
  for (const number of [2, 3]) {
    await click(button(text.faceNumber(number)));
    expect(server.asked.at(-1)?.body).toEqual({
      model: "sface",
      vector: [VECTOR + number - 1, 0],
    });
  }
  const pressed = screen.getAllByRole("button", { pressed: true });
  expect(pressed.map((one) => one.textContent)).toEqual([text.faceNumber(3)]);
  expect(headline()).toBe(
    text.similarFoundFor(text.faceNumber(3), text.similarFound(2)),
  );
});

const outlines = () =>
  [...document.querySelectorAll(".outline")].map((one) => one.textContent);
const choices = () =>
  within(screen.getByRole("list", { name: text.chooseFace }))
    .getAllByRole("button")
    .map((one) => one.textContent);

test("the only face is called by its name, as a guess", async () => {
  server.look = () => recognised(person);
  await open("/search/example");
  await choose(file());
  // Read aloud, because the outline is not.
  const status = screen.getByText(text.facesInExample(1, "Anna"));
  expect(status).toHaveAttribute("role", "status");
  expect(status).toHaveTextContent("probably Anna");
  expect(outlines()).toEqual([text.probably("Anna")]);
  expect(headline()).toBe(
    text.similarFoundFor(text.probably("Anna"), text.similarFound(2)),
  );
  await click(screen.getByRole("link", { name: text.aboutPerson("Anna") }));
  expect(at()).toBe("/people/7");
});

test("recognised faces have names, and the others keep their number", async () => {
  server.look = () => recognised(null, person, null);
  await open("/search/example");
  await choose(file());
  screen.getByText(text.facesInExample(3));
  const names = [text.faceNumber(1), text.probably("Anna"), text.faceNumber(3)];
  expect(choices()).toEqual(names);
  expect(outlines()).toEqual(["1", text.probably("Anna"), "3"]);

  const link = () =>
    screen.queryByRole("link", { name: text.aboutPerson("Anna") });
  expect(link()).toBeNull(); // nobody is chosen yet
  for (const [index, name] of names.entries()) {
    await click(button(name));
    expect(headline()).toBe(text.similarFoundFor(name, text.similarFound(2)));
    expect(link() !== null).toBe(index === 1);
  }
});

test("two people with the same name can be told apart", async () => {
  const other = { id: 8, name: "anna" };
  server.look = () => recognised(person, { id: 9, name: "Tom" }, other);
  await open("/search/example");
  await choose(file());
  const names = [
    text.probably("Anna", 1),
    text.probably("Tom"),
    text.probably("anna", 3),
  ];
  expect(new Set(names).size).toBe(3);
  expect(choices()).toEqual(names);
  expect(outlines()).toEqual(names);
  await click(button(text.probably("anna", 3)));
  expect(headline()).toBe(
    text.similarFoundFor(text.probably("anna", 3), text.similarFound(2)),
  );
  expect(
    screen.getByRole("link", { name: text.aboutPerson("anna") }),
  ).toHaveAttribute("href", "/people/8");
});

test("the browser keeps nothing about the photo", async () => {
  server.look = () => recognised(null, person);
  server.find = (after) =>
    after ? page([7], { total: 61 }) : page([9], { total: 61, next: "0.7_9" });
  const states: unknown[] = [];
  const remember = (method: "pushState" | "replaceState") => {
    const real = window.history[method].bind(window.history);
    vi.spyOn(window.history, method).mockImplementation((...step) => {
      states.push(step);
      real(...step);
    });
  };
  remember("pushState");
  remember("replaceState");
  const { unmount } = await open("/search/example");
  await choose(file());
  await click(button(text.probably("Anna")));
  await click(button(text.olderPhotos));
  expect(server.asked.at(-1)?.body).toMatchObject({ after: "0.7_9" });
  expect(at()).toBe("/search/example"); // the page of the results is not in the address

  // The search is still there after looking at a result.
  await click(photoLinks()[0]);
  expect(at()).toBe("/search/example/photos/7");
  const before = server.asked.length;
  fireEvent.keyDown(document.body, { key: "Escape" });
  await settle();
  expect(at()).toBe("/search/example");
  screen.getByText(text.photoPage(2, 2));
  expect(server.asked).toHaveLength(before);

  const kept = JSON.stringify([
    states,
    window.history.state,
    Object.entries(localStorage),
    Object.entries(sessionStorage),
    document.cookie,
    server.asked.map(({ address }) => address),
    document.title,
  ]);
  for (const secret of [
    ...["garden", "Anna", PREVIEW, "0.12", "1.12", "0.7_9", "after"],
  ])
    expect(kept).not.toContain(secret);
  expect(states.length).toBeGreaterThan(1);
  vi.restoreAllMocks();

  // As after reloading.
  unmount();
  await open("/search/example");
  expect(screen.queryByAltText(text.examplePhoto)).toBeNull();
  expect(screen.queryByRole("heading", { level: 2 })).toBeNull();
});

test("an open result survives reloading, and closes to an empty page", async () => {
  await open("/search/example/photos/9");
  screen.getByRole("dialog");
  await click(button(text.close));
  expect(at()).toBe("/search/example");
  expect(server.asked).toEqual([]);
});

test.each([413, 415, 422, 503, 500])(
  "a photo that is refused with %i gets a sentence",
  async (status) => {
    server.look = () => new Response(null, { status });
    await open("/search/example");
    await choose(file());
    expect(screen.getByRole("alert")).toHaveTextContent(
      text.exampleProblems[status] ?? text.serverProblem,
    );
    expect(server.asked).toHaveLength(1);
    // Another try starts from nothing.
    server.look = () => example(1);
    await choose(file());
    expect(screen.queryByRole("alert")).toBeNull();
    expect(headline()).toBe(text.similarFound(2));
  },
);

test("a file that is too large is not even sent", async () => {
  await open("/search/example");
  const large = file();
  Object.defineProperty(large, "size", { value: LARGEST + 1 });
  await choose(large);
  expect(screen.getByRole("alert")).toHaveTextContent(
    text.exampleProblems[413] ?? "",
  );
  expect(server.asked).toEqual([]);
});

test("says when there is no face", async () => {
  server.look = () => example(0);
  await open("/search/example");
  await choose(file());
  screen.getByText(text.facesInExample(0));
  expect(server.asked).toHaveLength(1);
});

test("another photo, or leaving, stops the search with the one before", async () => {
  let release: (answer: Response) => void = () => undefined;
  server.look = () =>
    new Promise<Response>((resolve) => {
      release = resolve;
    });
  await open("/search/example");
  await choose(file());
  screen.getByText(text.lookingForFaces);
  const releaseFirst = release;
  await choose(file("other.jpg"));
  expect(server.signals.map((signal) => signal.aborted)).toEqual([true, false]);
  releaseFirst(Response.json(example(2)));
  await settle();
  screen.getByText(text.lookingForFaces);
  await click(screen.getByRole("link", { name: text.people }));
  expect(server.signals.map((signal) => signal.aborted)).toEqual([true, true]);
});

test("a photo can be dropped on the page", async () => {
  await open("/search/example");
  const dropped = new Event("drop", { bubbles: true, cancelable: true });
  Object.assign(dropped, {
    dataTransfer: { types: ["Files"], files: [file()] },
  });
  act(() => {
    document.body.dispatchEvent(dropped);
  });
  await settle();
  expect(dropped.defaultPrevented).toBe(true);
  expect(headline()).toBe(text.similarFound(2));
});

test("the photo is only added when someone asks for it", async () => {
  await open("/search/example");
  await choose(file());
  const uploads = () =>
    server.asked.filter(({ address }) => address.includes("uploads"));
  expect(uploads()).toEqual([]);

  server.upload = () => new Response(null, { status: 507 });
  await click(button(text.addExample));
  expect(screen.getByRole("alert")).toHaveTextContent(
    text.uploadProblems[507] ?? "",
  );
  server.upload = () => Response.json({ id: 1, already_there: false });
  button(text.addExample).focus();
  await click(button(text.addExample));
  screen.getByText(text.exampleStates.added);
  expect(screen.queryByRole("alert")).toBeNull();
  expect(button(text.addExample)).toHaveFocus();
  await click(button(text.addExample)); // once is enough
  expect(uploads().map(({ address }) => address)).toEqual([
    "/api/uploads?name=cousin-in-the-garden.jpg",
    "/api/uploads?name=cousin-in-the-garden.jpg",
  ]);
});

test("returns to the login page when the login has ended", async () => {
  server.look = () => new Response(null, { status: 401 });
  await open("/search/example");
  await choose(file());
  screen.getByRole("heading", { name: text.loginTitle });
});

const whoIs = (name: string) => screen.getByRole("combobox", { name });
function save(field: HTMLElement, name: string) {
  fireEvent.change(field, { target: { value: name } });
  const form = field.closest("form");
  if (form) fireEvent.submit(form);
  return settle();
}
const changes = () =>
  server.asked.filter(({ address }) => address.startsWith("/api/people"));

test("a face without similar ones can get a name, and that can be undone", async () => {
  server.find = () => page([]);
  await open("/search/face/15");
  expect(headline()).toBe(text.similarFound(0));
  await save(whoIs(text.whoIsThis), "Eve");
  expect(changes()).toEqual([
    {
      ...{ method: "POST", address: "/api/people" },
      body: { faces: [15], name: "Eve", same_name: false },
    },
  ]);
  expect(screen.getByText(text.whoIsExample("Eve", true))).toBeInTheDocument();
  expect(screen.getByText(text.facesMoved(1, "Eve"))).toBeInTheDocument();
  await click(button(text.undo));
  expect(screen.getByText(text.whoIsExample(null, false))).toBeInTheDocument();
});

test("chosen similar faces go to the same person, whichever page they are on", async () => {
  server.find = (after) =>
    after ? page([7], { total: 3 }) : page([9, 8], { next: "0.7_8", total: 3 });
  await open("/search/face/15");
  await click(screen.getAllByRole("checkbox")[0]);
  await click(button(text.olderPhotos));
  await click(screen.getAllByRole("checkbox")[0]);
  expect(screen.getByText(text.alsoChosen(2))).toBeInTheDocument();

  const field = whoIs(text.whoIsThis);
  fireEvent.change(field, { target: { value: "to" } });
  fireEvent.keyDown(field, { key: "ArrowDown" });
  fireEvent.keyDown(field, { key: "Enter" });
  await settle();
  expect(changes()).toEqual([
    {
      ...{ method: "POST", address: "/api/people/2/faces" },
      body: { faces: [15, 90, 70] },
    },
  ]);
  expect(screen.queryByText(text.alsoChosen(2))).toBeNull();
});

test("a guess can be confirmed, and other faces say who they are", async () => {
  server.who = { person: { id: 2, name: "Tom" }, confirmed: false };
  await open("/search/face/15");
  expect(screen.getByText(text.whoIsExample("Tom", false))).toBeInTheDocument();
  expect(screen.getByRole("checkbox", { name: /Anna/ })).toBeInTheDocument();
  await click(button(text.thisIs("Tom")));
  expect(changes()[0]?.address).toBe("/api/people/2/faces");
  expect(screen.queryByRole("button", { name: text.thisIs("Tom") })).toBeNull();
});

test("M7: a similar face in a movie says its time, and opens the movie there", async () => {
  const moment = {
    seen_from_ms: 65_000,
    seen_at_ms: 66_000,
    seen_to_ms: 70_000,
  };
  server.find = () => {
    const found = page([9], { movies: 1, photo_id: 5, ...moment });
    return {
      ...found,
      photos: found.photos.map((photo) => ({
        ...{ ...photo, ...moment, kind: "movie", length_ms: 80_000 },
      })),
    };
  };
  await open("/search/face/12");
  expect(headline()).toBe("1 movie with similar faces");
  screen.getByText(text.fromTime("1:05"));
  expect(
    screen.getByRole("link", { name: "Movie with this face, from 1:05" }),
  ).toHaveAttribute("href", "/photos/5?at=65000");
  await click(
    screen.getByRole("link", {
      name: "Movie without a date, 1 minute and 20 seconds long",
    }),
  );
  expect(at()).toBe("/search/face/12/photos/9?at=65000&face=90");
  fireEvent.keyDown(document.body, { key: "Escape" });
  await settle();
  expect(at()).toBe("/search/face/12");
});
