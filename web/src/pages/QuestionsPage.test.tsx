import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type { AnswerKind, Question } from "../api";
import { App } from "../App";
import { text } from "../text";

const anna = { id: 1, name: "Anna" };
const tom = { id: 2, name: "Tom" };
const about = (face_id: number, person = anna): Question => ({
  face_id,
  person,
  examples: [person.id * 100, person.id * 100 + 1],
});

/** What the server has. A test can change it at any time. */
let server: {
  open: Question[];
  answers: { face: number; person: number; answer: AnswerKind }[];
  undone: number[];
  /** What an answer changes besides its own question. */
  onAnswer: (face: number, answer: AnswerKind) => void;
  /** The status to refuse answers and undoing with. 0 means that there is no connection. */
  refuse: number | null;
  /** Answers wait here while it is set. */
  gate: Promise<void> | null;
  /** The same for where a face is. */
  faceGate: Promise<void> | null;
  asked: string[];
  /** What was asked for in "Someone else". */
  named: { address: string; body: unknown }[];
  /** People who have a name already, when a new one is given. */
  taken: boolean;
};
let now: number;

beforeEach(() => {
  server = {
    open: [],
    answers: [],
    undone: [],
    onAnswer: () => undefined,
    refuse: null,
    gate: null,
    faceGate: null,
    asked: [],
    named: [],
    taken: false,
  };
  now = 0;
  vi.spyOn(performance, "now").mockImplementation(() => now);
  localStorage.clear();
  window.history.replaceState(null, "", "/questions");
});

function list(first?: number, limit = 10) {
  const open = [...server.open].sort(
    (one, other) =>
      Number(other.face_id === first) - Number(one.face_id === first),
  );
  return { open: open.length, questions: open.slice(0, limit) };
}

async function reply(address: string, options?: RequestInit) {
  const url = new URL(address, "http://face.test");
  server.asked.push(address);
  if (url.pathname === "/api/session")
    return Response.json({
      needs_setup: false,
      account: { name: "Owner", role: "owner" },
    });
  if (url.pathname === "/api/questions") {
    const first = Number(url.searchParams.get("first") ?? NaN);
    return Response.json(
      list(first, Number(url.searchParams.get("limit") ?? 10)),
    );
  }
  const ofFace = /^\/api\/faces\/(\d+)$/.exec(url.pathname)?.[1];
  if (ofFace) {
    if (server.faceGate) await server.faceGate;
    if (server.refuse) return new Response(null, { status: server.refuse });
    return Response.json({
      ...{ id: Number(ofFace), photo_id: 5, confirmed: false, person: null },
      ...{ seen_from_ms: null, seen_at_ms: null, seen_to_ms: null },
    });
  }
  if (url.pathname === "/api/photos/5/original/state")
    return Response.json({ problem: null });
  if (url.pathname === "/api/photos/5") {
    const one = (id: number, left: number, person: object | null) => ({
      ...{ id, left, top: 0.1, right: left + 0.2, bottom: 0.3, person },
      ...{ seen_from_ms: null, seen_at_ms: null, seen_to_ms: null },
    });
    return Response.json({
      ...{ id: 5, kind: "photo", length_ms: null, width: 400, height: 300 },
      ...{ taken_at: null, spot: null, place: null, shown: true },
      ...{ files: [], copies: [], different: [] },
      faces: [one(10, 0.1, tom), one(11, 0.5, null)],
    });
  }
  const known = {
    ...{ ...tom, hidden: false, faces: 1, photos: 1, movies: 0 },
    ...{ face_id: 200, face_chosen: false },
  };
  if (url.pathname === "/api/people" && options?.method !== "POST")
    return Response.json({ total: 1, people: [known] });
  if (/^\/api\/(people|faces)\b/.test(url.pathname)) {
    if (server.refuse) return new Response(null, { status: server.refuse });
    const body = JSON.parse(options?.body as string) as {
      faces?: number[];
      name?: string;
      same_name?: boolean;
    };
    server.named.push({ address: url.pathname, body });
    if (url.pathname === "/api/faces/undo") {
      server.open.push(about(1));
      return new Response(null, { status: 204 });
    }
    if (server.taken && body.name && !body.same_name)
      return Response.json(
        { detail: { reason: "name taken", people: [known] } },
        { status: 409 },
      );
    server.open = server.open.filter(
      (one) => !body.faces?.includes(one.face_id),
    );
    return Response.json({
      ...{ ...known, name: body.name ?? known.name },
      answers: [7, 8],
    });
  }
  if (!url.pathname.startsWith("/api/questions/answers"))
    throw new TypeError("Failed to fetch");
  if (server.gate) await server.gate;
  if (server.refuse === 0) throw new TypeError("Failed to fetch");
  if (server.refuse) return new Response(null, { status: server.refuse });
  const body = JSON.parse(options?.body as string) as {
    face_id: number;
    person_id: number;
    answer: AnswerKind;
    first?: number;
  };
  if (url.pathname.endsWith("/undo")) {
    const id = Number(url.pathname.split("/").at(-2));
    const answer = server.answers[id];
    if (!answer) return new Response(null, { status: 404 });
    server.undone.push(id);
    const person = answer.person === anna.id ? anna : tom;
    server.open.push(about(answer.face, person));
    return Response.json(list(body.first ?? answer.face));
  }
  const { face_id: face, person_id: person, answer } = body;
  server.open = server.open.filter((question) => question.face_id !== face);
  server.answers.push({ face, person, answer });
  server.onAnswer(face, answer);
  return Response.json({
    answer_id: server.answers.length - 1,
    ...list(body.first),
  });
}

async function open(...questions: Question[]) {
  server.open = questions;
  vi.stubGlobal("fetch", vi.fn(reply));
  render(<App />);
  await screen.findByRole("heading", { level: 1, name: text.questions });
  if (questions.length > 0) await screen.findByRole("heading", { level: 2 });
}

const question = () => screen.getByRole("heading", { level: 2 }).textContent;
const picture = () => screen.getByRole("img", { name: text.askedFace });
const shownFace = () => picture().getAttribute("src");
const face = (id: number) => `/api/faces/${String(id)}/picture`;
/** What a screen reader reads when it changes. */
const announced = () => within(screen.getByRole("main")).getByRole("status");
const button = (name: string) => screen.getByRole("button", { name });
const given = () => server.answers.map(({ face, answer }) => [face, answer]);

/** The picture appears, and the person takes a moment to look at it. */
function lookAtFace(milliseconds = 1000) {
  fireEvent.load(picture());
  now += milliseconds;
}

function press(key: string, options: KeyboardEventInit = {}) {
  return fireEvent.keyDown(document.activeElement ?? document.body, {
    key,
    ...options,
  });
}

/** Until everything that was sent has been answered. */
async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
}

function block() {
  let release: () => void = () => undefined;
  server.gate = new Promise((resolve) => {
    release = resolve;
  });
  return () => {
    server.gate = null;
    release();
  };
}

test("shows the face next to confirmed faces, with the name in the question", async () => {
  await open(about(11), about(12, tom));
  expect(question()).toBe(text.isThis("Anna"));
  expect(shownFace()).toBe(face(11));
  const confirmed = within(screen.getByRole("list")).getAllByRole("img");
  expect(confirmed.map((image) => image.getAttribute("src"))).toEqual([
    face(100),
    face(101),
  ]);
  expect(confirmed[0]).toHaveAccessibleName(text.confirmedFace("Anna", 1));
  screen.getByText(text.openQuestions(2));
  screen.getByText(text.noFaceToSee);
});

test.each([
  [text.keys.yes, text.answers.yes, "yes"],
  [text.keys.no, text.answers.no, "no"],
  [text.keys["not sure"], text.answers["not sure"], "not sure"],
] as const)("the key %s and the button %s say %s", async (key, name, kind) => {
  await open(about(11), about(12, tom), about(13));
  expect(button(name).textContent).toBe(name + key);
  expect(button(name)).toHaveAttribute("aria-keyshortcuts", key);
  lookAtFace();
  press(key.toLowerCase());
  expect(shownFace()).toBe(face(12)); // without waiting for the server
  lookAtFace();
  fireEvent.click(button(name));
  await settle();
  expect(server.answers).toEqual([
    { face: 11, person: anna.id, answer: kind },
    { face: 12, person: tom.id, answer: kind },
  ]);
  expect(shownFace()).toBe(face(13));
});

test("undo takes the last answers back, one after another", async () => {
  await open(about(11), about(12, tom), about(13));
  expect(button(text.undo)).toHaveAttribute("aria-disabled", "true");
  press(text.keys.undo);
  lookAtFace();
  press("y");
  lookAtFace();
  press("n");
  await settle();
  press("u");
  expect([shownFace(), question()]).toEqual([face(12), text.isThis("Tom")]);
  screen.getByText(text.answerUndone);
  now += 1000;
  fireEvent.click(button(text.undo));
  expect(shownFace()).toBe(face(11));
  await settle();
  expect(server.undone).toEqual([1, 0]);
  expect(shownFace()).toBe(face(11));
  screen.getByText(text.openQuestions(3));
  expect(button(text.undo)).toHaveAttribute("aria-disabled", "true");
  lookAtFace();
  press("n");
  await settle();
  expect(given().at(-1)).toEqual([11, "no"]);
});

test("undo works before the answer has reached the server", async () => {
  const release = block();
  await open(about(11), about(12));
  lookAtFace();
  press("y");
  press("u");
  expect(shownFace()).toBe(face(11));
  release();
  await settle();
  expect([given(), server.undone]).toEqual([[[11, "yes"]], [0]]);
  expect(shownFace()).toBe(face(11));
});

test("a second press that comes too fast does not answer the next question", async () => {
  await open(about(11), about(12), about(13));
  press("y"); // nobody has seen the face yet
  lookAtFace();
  press("y");
  press("y");
  fireEvent.click(button(text.answers.yes));
  lookAtFace(200);
  press("y");
  await settle();
  expect(given()).toEqual([[11, "yes"]]);
  now += 200;
  press("y");
  await settle();
  expect(given()).toEqual([
    [11, "yes"],
    [12, "yes"],
  ]);
});

test("a second undo that comes too fast does nothing", async () => {
  await open(about(11), about(12), about(13));
  for (const key of ["y", "n"]) {
    lookAtFace();
    press(key);
  }
  press("u");
  press("u");
  await settle();
  expect(server.undone).toEqual([1]);
});

test("a picture that cannot be loaded does not block the answers", async () => {
  await open(about(11));
  fireEvent.error(picture());
  now += 1000;
  press("n");
  await settle();
  expect(given()).toEqual([[11, "no"]]);
});

test("holding a key down answers once", async () => {
  await open(about(11), about(12));
  lookAtFace();
  press("y");
  lookAtFace();
  press("y", { repeat: true });
  const yes = button(text.answers.yes);
  expect(fireEvent.keyDown(yes, { key: "Enter", repeat: true })).toBe(false);
  expect(fireEvent.keyDown(yes, { key: "Enter" })).toBe(true);
  await settle();
  expect(given()).toEqual([[11, "yes"]]);
});

test("keys keep their other meanings", async () => {
  await open(about(11));
  lookAtFace();
  for (const other of ["ctrlKey", "metaKey", "altKey"])
    expect(press("y", { [other]: true })).toBe(true);

  const field = document.body.appendChild(document.createElement("input"));
  field.focus();
  press("y");
  field.remove();

  fireEvent.click(button(text.changePassword));
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "y" });
  fireEvent.keyDown(document.body, { key: "y" });
  fireEvent.click(button(text.cancel));
  await settle();
  expect(given()).toEqual([]);
  press("y");
  await settle();
  expect(given()).toEqual([[11, "yes"]]);
});

test("single keys can be turned off, and stay off", async () => {
  await open(about(11));
  const setting = screen.getByRole("checkbox", { name: text.useKeys });
  fireEvent.click(setting);
  setting.focus();
  lookAtFace();
  press("y");
  await settle();
  expect(given()).toEqual([]);
  expect(button(text.answers.yes).textContent).toBe(text.answers.yes);
  expect(localStorage.getItem("face-single-keys")).toBe("off");
  fireEvent.click(setting);
  press("y"); // also with the focus on the setting itself
  await settle();
  expect(given()).toEqual([[11, "yes"]]);
});

test("a question that an answer has closed makes way for the next one", async () => {
  await open(about(11), about(12), about(13, tom));
  server.onAnswer = () => {
    server.open = [about(13, tom), about(14)];
  };
  lookAtFace();
  press("y");
  expect(shownFace()).toBe(face(12));
  lookAtFace();
  await settle();
  expect(shownFace()).toBe(face(13));
  expect(announced()).toHaveTextContent(text.questionClosed);
  press("y"); // meant for the question that was there until now
  await settle();
  expect(given()).toEqual([[11, "yes"]]);
});

test("the question on the screen stays when others come before it", async () => {
  await open(about(11), about(12));
  server.onAnswer = () => {
    server.open = [about(14, tom), about(15, tom), about(12)];
  };
  lookAtFace();
  press("y");
  await settle();
  expect(shownFace()).toBe(face(12));
  screen.getByText(text.openQuestions(3));
  lookAtFace();
  press("n");
  expect(shownFace()).toBe(face(14));
  await settle();
});

test("a slow server gets all answers in order and cannot bring old questions back", async () => {
  const release = block();
  await open(about(11), about(12), about(13), about(14));
  for (const key of ["y", "n", "s"]) {
    lookAtFace();
    press(key);
  }
  expect(shownFace()).toBe(face(14));
  release();
  await settle();
  expect(given()).toEqual([
    [11, "yes"],
    [12, "no"],
    [13, "not sure"],
  ]);
  expect(shownFace()).toBe(face(14));
  screen.getByText(text.openQuestions(1));
});

test("an answer that could not be saved is asked again", async () => {
  await open(about(11), about(12), about(13));
  lookAtFace();
  press("y");
  await settle();
  server.refuse = 0;
  lookAtFace();
  press("n");
  lookAtFace();
  press("n");
  await screen.findByText(text.answersNotSaved);
  await settle();
  expect(shownFace()).toBe(face(12));
  server.refuse = null;
  now += 1000;
  press("u"); // the last answer that was saved
  await settle();
  expect(server.undone).toEqual([0]);
  expect(shownFace()).toBe(face(11));
});

test("an undo that failed can be tried again", async () => {
  await open(about(11), about(12));
  lookAtFace();
  press("y");
  await settle();
  server.refuse = 500;
  press("u");
  await screen.findByText(text.answersNotSaved);
  await settle();
  expect(shownFace()).toBe(face(12));
  server.refuse = null;
  now += 1000;
  press("u");
  await settle();
  expect(shownFace()).toBe(face(11));
});

test("goes on when the face is gone", async () => {
  await open(about(11), about(12));
  server.refuse = 404;
  server.open = [about(12)];
  lookAtFace();
  press("y");
  await screen.findByText(text.faceGone);
  await settle();
  expect(shownFace()).toBe(face(12));
  expect(button(text.undo)).toHaveAttribute("aria-disabled", "true");
});

test("reads each new question aloud, and keeps the focus on the button", async () => {
  await open(about(11), about(12));
  const status = announced();
  const before = within(status).getByRole("heading");
  const yes = button(text.answers.yes);
  yes.focus();
  lookAtFace();
  fireEvent.click(yes);
  expect(status).toHaveTextContent(text.yourAnswer.yes);
  expect(status).toHaveTextContent(text.isThis("Anna"));
  // The text is the same, so it must be a new element, or nobody hears it.
  expect(within(status).getByRole("heading")).not.toBe(before);
  expect(yes).toHaveFocus();
  await settle();
  expect(yes).toHaveFocus();
});

test("says when nothing is left to ask, and undo still works", async () => {
  await open(about(11));
  const yes = button(text.answers.yes);
  yes.focus();
  lookAtFace();
  fireEvent.click(yes);
  expect(yes).toHaveFocus(); // more questions could follow
  await screen.findByText(text.noQuestions);
  expect(screen.queryByRole("button", { name: text.answers.yes })).toBeNull();
  expect(document.activeElement).toHaveTextContent(text.noQuestions);
  press("u");
  await settle();
  expect(shownFace()).toBe(face(11));
});

test("without questions it explains when they appear", async () => {
  await open();
  await screen.findByText(text.noQuestions);
  expect(screen.queryByText(text.noFaceToSee)).toBeNull();
  expect(screen.queryByRole("button", { name: text.undo })).toBeNull();
  expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
});

test("the menu shows how many are open, and asks once for each page", async () => {
  await open(about(11), about(12));
  const menu = within(screen.getByRole("navigation"));
  const link = menu.getByRole("link", { name: text.questionsLink(2) });
  expect(link).toHaveAttribute("aria-current", "page");
  lookAtFace();
  press("y");
  await menu.findByRole("link", { name: text.questionsLink(1) });
  const counts = () =>
    server.asked.filter((address) => address === "/api/questions?limit=0");
  expect(counts()).toHaveLength(0);
  server.open = [];
  fireEvent.click(menu.getByRole("link", { name: text.photos }));
  await menu.findByRole("link", { name: text.questionsLink(0) });
  await settle();
  expect(counts()).toHaveLength(1);
});

test("offers to try again when the app cannot be reached", async () => {
  await open();
  await screen.findByText(text.noQuestions);
  fireEvent.click(screen.getByRole("link", { name: text.photos }));
  await screen.findByRole("heading", { level: 1, name: text.photos });
  vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("no")));
  fireEvent.click(screen.getByRole("link", { name: text.questions }));
  await screen.findByRole("alert");
  vi.stubGlobal("fetch", vi.fn(reply));
  server.open = [about(11)];
  fireEvent.click(button(text.tryAgain));
  await screen.findByRole("heading", { level: 2 });
  expect(screen.queryByRole("alert")).toBeNull();
});

test("returns to the login page when the login has ended", async () => {
  await open(about(11));
  server.refuse = 401;
  lookAtFace();
  press("y");
  await screen.findByRole("heading", { name: text.loginTitle });
});

const dialog = () => within(screen.getByRole("dialog"));
const someoneElse = () =>
  screen.getByRole("button", { name: new RegExp(`^${text.someoneElse}`) });

async function typeWho(name: string) {
  const field = await dialog().findByRole("combobox");
  fireEvent.change(field, { target: { value: name } });
  return field;
}

function send(field: HTMLElement) {
  const form = field.closest("form");
  if (form) fireEvent.submit(form);
}

test("says that a face is someone else we know, and undoes it", async () => {
  await open(about(1), about(2));
  fireEvent.keyDown(window, { key: text.keys.someoneElse });
  const field = await typeWho("to");
  await screen.findByRole("option", { name: /Tom/ });
  fireEvent.keyDown(field, { key: "ArrowDown" });
  fireEvent.keyDown(field, { key: "Enter" });
  await screen.findByText(text.yourAnswerWas("Tom"));
  expect(screen.queryByRole("dialog")).toBeNull();
  expect(server.named).toEqual([
    {
      address: "/api/people/2/faces",
      body: { faces: [1], instead_of: anna.id },
    },
  ]);
  expect(shownFace()).toBe(face(2));

  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
  fireEvent.click(
    screen.getByRole("button", { name: new RegExp(`^${text.undo}`) }),
  );
  await screen.findByText(text.answerUndone);
  expect(shownFace()).toBe(face(1));
  await vi.waitFor(() => {
    expect(server.named.at(-1)).toEqual({
      address: "/api/faces/undo",
      body: { answers: [7, 8] },
    });
  });
});

test("adds someone new, and asks when the name is taken", async () => {
  server.taken = true;
  await open(about(1), about(2), about(3));
  fireEvent.click(someoneElse());
  expect(
    dialog().getByRole("link", { name: text.someoneElseSimilar }),
  ).toHaveAttribute("href", "/search/face/1");
  send(await typeWho("Tom"));
  await screen.findByRole("heading", { name: text.sameNameTitle("Tom") });
  fireEvent.click(
    dialog().getByRole("button", { name: text.otherPerson("Tom") }),
  );
  await screen.findByText(text.yourAnswerWas("Tom"));
  expect(server.named.at(-1)).toEqual({
    address: "/api/people",
    body: { faces: [1], name: "Tom", same_name: true, instead_of: anna.id },
  });
  expect(shownFace()).toBe(face(2));
});

test("keeps the question when someone else could not be saved", async () => {
  await open(about(1));
  server.refuse = 500;
  fireEvent.click(someoneElse());
  send(await typeWho("Eve"));
  await screen.findByText(text.serverProblem);
  expect(shownFace()).toBe(face(1));
  fireEvent.click(someoneElse()); // opens again
  expect(await dialog().findByRole("combobox")).toHaveValue("");
});

const viewer = () =>
  screen.findByRole("dialog", { name: text.photos }).then(() =>
    // Its title is that of the photo once that is known.
    screen.findByText(text.askedFace, { selector: "dialog small" }),
  );

test.each(["key", "button"])(
  "the %s shows the whole photo, and the question waits",
  async (way) => {
    await open(about(11), about(12, tom));
    lookAtFace();
    if (way === "key") press(text.keys.wholePhoto);
    else fireEvent.click(button(text.wholePhoto));
    await viewer();
    const outlines = [...document.querySelectorAll(".outline")];
    expect(outlines.map((one) => [one.className, one.textContent])).toEqual([
      ["outline beside", "Tom"],
      ["outline asked", text.maybe("Anna")],
    ]);
    const dialog = screen.getByRole("dialog");
    fireEvent.keyDown(dialog, { key: "y" }); // means nothing there
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(document.querySelector("dialog.viewer")).toBeNull();
    expect(button(text.wholePhoto)).toHaveFocus();
    await settle();
    expect([given(), shownFace()]).toEqual([[], face(11)]);
    press("y");
    await settle();
    expect(given()).toEqual([[11, "yes"]]);
    expect(document.querySelector("dialog.viewer")).toBeNull();
  },
);

test("a photo that arrives after the answer never opens by itself", async () => {
  await open(about(11), about(12, tom));
  lookAtFace();
  let arrive = () => {
    /* set below */
  };
  server.faceGate = new Promise((done) => {
    arrive = done;
  });
  press(text.keys.wholePhoto);
  press("y");
  await settle();
  expect(shownFace()).toBe(face(12));
  arrive();
  await settle();
  now += 1000;
  press(text.keys.undo);
  await settle();
  expect(shownFace()).toBe(face(11));
  expect(document.querySelector("dialog.viewer")).toBeNull();
});

test("a face that is gone has no photo to show", async () => {
  await open(about(11), about(12, tom));
  server.refuse = 404;
  server.open = [about(12, tom)];
  fireEvent.click(button(text.wholePhoto));
  await screen.findByText(text.faceGone);
  await settle();
  expect(shownFace()).toBe(face(12));
});
