import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type {
  LookalikeFile,
  LookalikePage,
  LookalikePhoto,
  LookalikeReport,
  Lookalikes,
  PhotoDetails,
} from "../api";
import { App } from "../App";
import { text } from "../text";

const words = text.lookalikes;

const list: LookalikePage = {
  ...{ open: 61, decided: 3, kept: 0, left: 0, page: 1, pages: 2 },
  groups: [
    {
      ...{ photo_id: 12, files: 7, photos: 3, state: "open" },
      ...{ size: 24_000_000, taken_at: "2023-07-01T12:30:05" },
    },
    {
      ...{ photo_id: 20, files: 2, photos: 1, state: "open" },
      ...{ size: 8_000_000, taken_at: null },
    },
  ],
};

const file = (id: number, more: Partial<LookalikeFile> = {}) => ({
  ...{ id, path: `Trip/${String(id)}.jpg`, uploaded: false },
  ...{ size: 5_000_000, stays: false, ...more },
});
const photo = (
  id: number,
  more: Partial<LookalikePhoto> = {},
): LookalikePhoto => ({
  ...{ id, kind: "photo", length_ms: null, copies: 0 },
  ...{ taken_at: "2023-07-01T12:30:05", width: 4000, height: 3000 },
  ...{ faces: 2, choice: null, new_files: false, by: null },
  ...{ files: [file(id * 10)], ...more },
});

let answers: Record<string, unknown>;
let group: Lookalikes | undefined;
let refuse: number | undefined;
let sent: { method: string; path: string; body: unknown }[];

/** Does with the group what the server does. */
function choose(method: string, id: number, what: string, body: unknown) {
  if (!group) return;
  const { seen, file_id, kept } = (body ?? {}) as {
    kept?: boolean;
    seen?: number[];
    file_id?: number;
  };
  const isPut = method === "PUT";
  group = {
    ...group,
    photos: group.photos.map((one): LookalikePhoto => {
      const isIt = one.id === id;
      if (what === "all-kept") return { ...one, choice: kept ? "kept" : null };
      if (what === "kept")
        return isIt ? { ...one, choice: isPut ? "kept" : null } : one;
      if (!isPut) return one.choice === "kept" ? one : { ...one, choice: null };
      if (isIt)
        return {
          ...{ ...one, choice: "favourite", by: "Owner" },
          files: one.files.map((other, index) => ({
            ...other,
            stays: file_id ? other.id === file_id : index === 0,
          })),
        };
      return one.choice !== "kept" && seen?.includes(one.id)
        ? { ...one, choice: "other" }
        : one;
    }),
  };
  const left = group.photos.filter((one) => one.choice !== "kept");
  const isDecided =
    left.filter((one) => one.choice === "favourite").length === 1 &&
    left.every((one) => one.choice);
  group.state =
    left.length === 0 ||
    (left.length === 1 && left.length < group.photos.length)
      ? "kept"
      : isDecided
        ? "decided"
        : "open";
}

function open(path: string, role: "owner" | "family" | null = "family") {
  window.history.replaceState(null, "", path);
  vi.stubGlobal(
    "fetch",
    vi.fn((address: string, options?: RequestInit) => {
      const answer = (body: unknown, status = 200) =>
        Promise.resolve(
          body === undefined
            ? new Response(null, { status })
            : Response.json(body, { status }),
        );
      const method = options?.method ?? "GET";
      if (method !== "GET") {
        const body: unknown =
          typeof options?.body === "string" ? JSON.parse(options.body) : null;
        sent.push({ method, path: address, body });
        if (refuse) return answer({}, refuse);
        const [, id, what = ""] =
          /^\/api\/lookalikes\/(\d+)\/(.*)$/.exec(address) ?? [];
        choose(method, Number(id), what, body);
        return answer(undefined, 204);
      }
      if (address === "/api/session")
        return answer({
          ...{ needs_setup: false, iam: null, visitors_may_look: true },
          account: role && { name: "Owner", role },
        });
      if (address in answers) {
        const given = answers[address];
        return typeof given === "number" ? answer({}, given) : answer(given);
      }
      if (/^\/api\/lookalikes\/\d+$/.test(address))
        return group ? answer(group) : answer({}, 404);
      if (address.endsWith("/original/state")) return answer({ problem: null });
      const [, id] = /^\/api\/photos\/(\d+)$/.exec(address) ?? [];
      if (id) return answer(details(Number(id)));
      return Promise.reject(new TypeError("Failed to fetch"));
    }),
  );
  render(<App />);
}

const details = (id: number): PhotoDetails => ({
  ...{ id, kind: "photo", length_ms: null, width: 4000, height: 3000 },
  ...{ taken_at: null, spot: null, place: null, files: [], faces: [] },
  ...{ shown: true, copies: [], different: [] },
});

const button = (name: string) => screen.getByRole("button", { name });
const favourite = (number: number) =>
  button(words.buttonFor(words.favourite, number));
const keep = (number: number) => button(words.buttonFor(words.keepToo, number));
const isPressed = (element: HTMLElement) =>
  element.getAttribute("aria-pressed") === "true";
/** As with the keyboard, which needs the focus. */
function press(element: HTMLElement) {
  element.focus();
  fireEvent.click(element);
}
const openGroup = async (path = "/similar/12") => {
  open(path);
  await screen.findByText(words.openHint);
};
const settled = () =>
  waitFor(() => {
    expect(document.querySelector('.toggle[aria-disabled="true"]')).toBeNull();
  });

beforeEach(() => {
  sent = [];
  refuse = undefined;
  answers = {
    "/api/lookalikes?show=open&page=1": list,
    "/api/questions?limit=0": { open: 0, questions: [] },
  };
  group = {
    ...{ photo_id: 12, state: "open", size: 24_000_000 },
    ...{ previous: 7, next: 20 },
    photos: [
      photo(12, { files: [file(1), file(2, { uploaded: true })] }),
      photo(13, { width: 800, height: 600, faces: 1 }),
      photo(14),
    ],
  };
  localStorage.clear();
});

test("lists the groups, and leads to each", async () => {
  open("/similar");
  const link = await screen.findByRole("link", {
    name: `July 1, 2023 ${words.filesIn(7, 3)} 24 MB`,
  });
  expect(link).toHaveAttribute("href", "/similar/12");
  screen.getByRole("link", { name: new RegExp(text.photoWithoutDate) });
  const which = within(
    screen.getByRole("navigation", { name: words.whichGroups }),
  );
  expect(
    which.getByRole("link", { name: words.show.open(61) }),
  ).toHaveAttribute("aria-current", "page");
  expect(
    which.getByRole("link", { name: words.show.decided(3) }),
  ).toHaveAttribute("href", "/similar?show=decided");
  expect(screen.getByRole("link", { name: words.toReport(3) })).toHaveAttribute(
    "href",
    "/similar/report",
  );
  const menu = screen.getByRole("navigation", { name: text.mainMenu });
  within(menu).getByRole("link", { name: words.tab });
  expect(screen.queryByText(words.left(0))).toBeNull();
});

test("the address holds the state and the page", async () => {
  const decided = { ...list, page: 2 };
  answers["/api/lookalikes?show=decided&page=1"] = { ...list, groups: [] };
  answers["/api/lookalikes?show=decided&page=2"] = decided;
  open("/similar?show=decided&page=2");
  await screen.findByText(text.photoPage(2, 2));
  const older = button(words.nextPage);
  expect(older).toHaveAttribute("aria-disabled", "true");
  fireEvent.click(button(words.previousPage));
  await screen.findByText(words.nothing.decided);
  expect(window.location.search).toBe("?show=decided");
  fireEvent.click(button(words.nextPage));
  await waitFor(() => {
    expect(window.location.search).toBe("?show=decided&page=2");
  });
});

test("an address that makes no sense shows the first page", async () => {
  open("/similar?show=all&page=-1");
  await screen.findByRole("link", { name: /July 1, 2023/ });
});

test("says why there are no groups, and that more may come", async () => {
  const none = { ...list, open: 0, decided: 0, pages: 0, groups: [] };
  answers["/api/lookalikes?show=open&page=1"] = { ...none, left: 5 };
  open("/similar");
  await screen.findByText(words.nothingFound);
  screen.getByText(words.left(5));
  // It looks again by itself.
  answers["/api/lookalikes?show=open&page=1"] = { ...list, left: 2 };
  await screen.findByRole("link", { name: /July 1/ }, { timeout: 4000 });
  // From now on, only when someone asks.
  answers["/api/lookalikes?show=open&page=1"] = { ...none, decided: 1 };
  fireEvent.click(button(text.updateList));
  await screen.findByText(words.nothing.open);
});

test("the pages can fail, and try again", async () => {
  answers = {};
  open("/similar");
  expect(await screen.findByRole("alert")).toHaveTextContent(
    text.serverProblem,
  );
  answers["/api/lookalikes?show=open&page=1"] = list;
  fireEvent.click(button(text.tryAgain));
  await screen.findByRole("link", { name: /July 1/ });
  expect(screen.queryByRole("alert")).toBeNull();
});

test.each(["/similar", "/similar/12", "/similar/report"])(
  "%s is not for visitors, and notices the end of a login",
  async (path) => {
    open(path, null);
    await screen.findByText(text.needsLogin);
    expect(screen.queryByRole("link", { name: words.tab })).toBeNull();
    document.body.innerHTML = "";
    answers["/api/lookalikes?show=open&page=1"] = 401;
    answers["/api/lookalikes/12"] = 401;
    answers["/api/lookalikes/report?page=1"] = 401;
    answers["/api/scan"] = 401;
    open(path);
    await waitFor(() => {
      expect(screen.queryByRole("heading", { name: words.title })).toBeNull();
      expect(screen.queryByRole("button", { name: text.logOut })).toBeNull();
    });
  },
);

test("shows what tells the photos of a group apart", async () => {
  await openGroup();
  screen.getByRole("heading", { name: words.groupTitle });
  screen.getByRole("heading", { name: words.filesIn(4, 3) });
  screen.getByText(words.states.open);
  screen.getByText(text.pixels(800, 600));
  screen.getByText(words.faces(1));
  screen.getByText("Trip/2.jpg");
  screen.getByText(`5 MB, ${text.inUploads}`);
  expect(screen.queryByRole("radio")).toBeNull();
  expect(screen.queryByText(words.isNew)).toBeNull();
});

test("choosing a favourite, and taking it back", async () => {
  await openGroup();
  press(favourite(2));
  await screen.findByText(words.states.decided);
  expect(sent).toEqual([
    {
      ...{ method: "PUT", path: "/api/lookalikes/13/favourite" },
      body: { seen: [12, 13, 14] },
    },
  ]);
  await settled();
  expect(isPressed(favourite(2))).toBe(true);
  expect(favourite(2)).toHaveFocus();
  screen.getByText(words.chosenBy("Owner"));
  screen.getByText(words.said.favourite(2));
  for (const link of screen.getAllByRole("link", { name: words.nextGroup }))
    expect(link).toHaveAttribute("href", "/similar/20");
  for (const link of screen.getAllByRole("link", { name: words.previousGroup }))
    expect(link).toHaveAttribute("href", "/similar/7");

  press(favourite(2));
  await screen.findByText(words.states.open);
  expect(sent[1]).toMatchObject({
    ...{ method: "DELETE", path: "/api/lookalikes/13/favourite" },
  });
});

test("choosing which file of the favourite stays", async () => {
  await openGroup();
  press(favourite(1));
  const stays = await screen.findByRole("group", { name: words.whichFile });
  await settled();
  const [first, second] = within(stays).getAllByRole("radio");
  if (!first || !second) throw new Error("There are not two files");
  expect(first).toBeChecked();
  fireEvent.click(second);
  await waitFor(() => {
    expect(second).toBeChecked();
  });
  expect(sent[1]?.body).toEqual({ seen: [12, 13, 14], file_id: 2 });
});

test("a kept photo moves to its own section, and the focus goes on", async () => {
  await openGroup();
  press(keep(2));
  const title = await screen.findByRole("heading", { name: words.keptPhotos });
  await settled();
  const section = title.closest("section");
  if (!section) throw new Error("There is no section");
  // It keeps its number.
  within(section).getByRole("heading", { name: words.photoNumber(2) });
  expect(document.getElementById("photo-14")).toHaveFocus();

  press(keep(2));
  await waitFor(() => {
    expect(screen.queryByText(words.keptPhotos)).toBeNull();
  });
  expect(document.getElementById("outcome")).toHaveFocus();
  expect(sent.map(({ method, path }) => [method, path])).toEqual([
    ["PUT", "/api/lookalikes/13/kept"],
    ["DELETE", "/api/lookalikes/13/kept"],
  ]);
});

test("keeping all, and undoing that", async () => {
  await openGroup();
  press(button(words.keepAll));
  await screen.findByText(words.states.kept);
  expect(sent[0]).toEqual({
    ...{ method: "PUT", path: "/api/lookalikes/12/all-kept" },
    body: { seen: [12, 13, 14], kept: true },
  });
  await settled();
  const undo = button(words.undoKeepAll);
  expect(undo).toHaveFocus();
  press(undo);
  await screen.findByText(words.states.open);
  expect(sent[1]?.body).toEqual({ seen: [12, 13, 14], kept: false });
});

test("says when only one photo is left, and when it was the last group", async () => {
  if (group)
    group = {
      ...{ ...group, state: "kept", previous: null, next: null },
      photos: [photo(12), photo(13, { choice: "kept" })],
    };
  await openGroup();
  const outcome = document.getElementById("outcome");
  expect(outcome).toHaveTextContent(words.states.oneLeft);
  expect(outcome).toHaveTextContent(words.nothingNext);
  expect(screen.queryByRole("link", { name: words.nextGroup })).toBeNull();
  expect(screen.queryByRole("link", { name: words.previousGroup })).toBeNull();
  screen.getByText(words.chosenBy(null));
});

test("new photos have to be looked at again", async () => {
  if (group)
    group.photos = [
      photo(12, {
        ...{ choice: "favourite", by: "Eve" },
        files: [file(1), file(2, { stays: true })],
      }),
      photo(13, { choice: "other" }),
      photo(14),
    ];
  await openGroup();
  screen.getByText(words.states.newPhotos);
  expect(screen.getAllByText(words.isNew)).toHaveLength(1);
  press(button(words.lookedAtAll));
  await screen.findByText(words.states.decided);
  expect(sent[0]?.body).toEqual({ seen: [12, 13, 14], file_id: 2 });
  expect(document.getElementById("next-group")).toHaveFocus();
});

test("of two favourites, pressing one makes it the only one", async () => {
  if (group)
    group.photos = [
      photo(12, { choice: "favourite" }),
      photo(13, { choice: "favourite" }),
    ];
  await openGroup();
  screen.getByText(words.states.severalFavourites);
  expect(screen.queryByRole("button", { name: words.lookedAtAll })).toBeNull();
  press(favourite(2));
  await screen.findByText(words.states.decided);
  expect(sent[0]).toMatchObject({
    ...{ method: "PUT", path: "/api/lookalikes/13/favourite" },
  });
});

test("says when the file that should stay is gone", async () => {
  if (group)
    group.photos = [
      photo(12, {
        choice: "favourite",
        files: [file(1, { stays: true }), file(2)],
      }),
      photo(13, { choice: "other" }),
    ];
  await openGroup();
  screen.getByText(words.states.fileGone);
  press(button(words.lookedAtAll));
  await screen.findByText(words.states.decided);
  // The file with the tick, so that it stays when it gets another name.
  expect(sent[0]?.body).toEqual({ seen: [12, 13], file_id: 1 });
});

test("says when the favourite has a file that nobody saw", async () => {
  if (group)
    group.photos = [
      photo(12, {
        ...{ choice: "favourite", new_files: true },
        files: [file(1, { stays: true }), file(2)],
      }),
      photo(13, { choice: "other" }),
    ];
  await openGroup();
  screen.getByText(words.states.newFiles);
  button(words.lookedAtAll);
});

test("closing a copy goes back to that copy", async () => {
  answers["/api/photos/13"] = {
    ...{ ...details(13), shown: false },
    copies: [{ id: 12, width: 4000, height: 3000, files: [] }],
  };
  await openGroup();
  const link = document.getElementById("photo-13");
  if (!link) throw new Error("no link to the copy");
  fireEvent.click(link);
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => {
    expect(document.title).not.toBe("");
  });
  await new Promise((done) => setTimeout(done, 50));
  fireEvent.keyDown(dialog, { key: "Escape" });
  await waitFor(() => {
    expect(document.getElementById("photo-13")).toHaveFocus();
  });
});

test("says when the favourite is gone", async () => {
  if (group)
    group.photos = [
      photo(12, { choice: "other" }),
      photo(13, { choice: "other" }),
    ];
  await openGroup();
  screen.getByText(words.states.favouriteGone);
});

test("a change that did not work says why", async () => {
  await openGroup();
  refuse = 500;
  press(favourite(1));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    text.serverProblem,
  );
  await settled();
  expect(isPressed(favourite(1))).toBe(false);
  refuse = 404;
  press(favourite(1));
  await screen.findByText(text.changedMeanwhile);
  await settled();
  // Someone else has deleted the rest.
  group = undefined;
  press(favourite(1));
  await screen.findByText(words.gone);
  expect(screen.getByRole("link", { name: words.toGroups })).toHaveAttribute(
    "href",
    "/similar",
  );
});

test("one change at a time", async () => {
  await openGroup();
  press(favourite(1));
  press(favourite(2));
  await screen.findByText(words.states.decided);
  await settled();
  expect(sent).toHaveLength(1);
});

test("an address without a number is no group", async () => {
  open("/similar/abc");
  await screen.findByRole("heading", { name: text.notFoundTitle });
});

const viewer = () => {
  const dialog = document.querySelector<HTMLElement>("dialog.viewer");
  if (!dialog) throw new Error("No photo is open");
  return within(dialog);
};
const inViewer = (name: string) => viewer().getByRole("button", { name });
const type = (key: string, options = {}) =>
  fireEvent.keyDown(document.body, { key, ...options });

test("choosing in the viewer, which keeps its order", async () => {
  await openGroup();
  fireEvent.click(document.getElementById("photo-13") ?? document.body);
  await viewer().findByText(words.keysHint);
  expect(inViewer(words.favourite)).toHaveTextContent(words.keys.favourite);
  expect(inViewer(words.keepToo)).toHaveTextContent(words.keys.keep);
  expect(window.location.pathname).toBe("/similar/12/photos/13");

  type("k");
  await waitFor(() => {
    expect(isPressed(inViewer(words.keepToo))).toBe(true);
  });
  viewer().getByText(words.said.kept(2));
  await settled();
  // On the page, it is the last one now.
  type("ArrowRight");
  await waitFor(() => {
    expect(window.location.pathname).toBe("/similar/12/photos/14");
  });
  expect(inViewer(text.nextPhoto)).toHaveAttribute("aria-disabled", "true");
  type("f", { repeat: true });
  expect(sent).toHaveLength(1);
  type("F");
  await waitFor(() => {
    expect(isPressed(inViewer(words.favourite))).toBe(true);
  });
  expect(sent[1]).toEqual({
    ...{ method: "PUT", path: "/api/lookalikes/14/favourite" },
    body: { seen: [12, 13, 14] },
  });
  await settled();
  type("Escape");
  await waitFor(() => {
    expect(document.getElementById("photo-14")).toHaveFocus();
  });
});

test("a problem shows in the viewer, and keys can be turned off", async () => {
  await openGroup();
  const setting = screen.getByRole("checkbox", { name: words.useKeys });
  fireEvent.click(setting);
  fireEvent.click(document.getElementById("photo-12") ?? document.body);
  await screen.findByText(text.viewerKeys);
  expect(viewer().queryByText(words.keysHint)).toBeNull();
  type("f");
  expect(sent).toEqual([]);
  refuse = 500;
  fireEvent.click(inViewer(words.favourite));
  expect(await viewer().findByRole("alert")).toHaveTextContent(
    text.serverProblem,
  );
});

const report: LookalikeReport = {
  ...{ groups: 1, files: 3, others: 2, others_size: 9_000_000, uploads: 1 },
  ...{ page: 1, pages: 1, checked_at: "2026-12-30T12:30:00Z" },
  items: [
    {
      photo_id: 12,
      files: [
        { id: 1, photo_id: 12, favourite: true, uploaded: false },
        { id: 2, photo_id: 12, favourite: false, uploaded: false },
        { id: 3, photo_id: 13, favourite: false, uploaded: true },
      ].map((one) => ({
        ...{ ...one, path: `Trip/${String(one.id)}.jpg`, size: 4_500_000 },
        ...{ width: 4000, height: 3000, taken_at: null },
      })),
    },
  ],
};

test("the report lists the files, and ticks the favourite", async () => {
  answers["/api/lookalikes/report?page=1"] = report;
  open("/similar/report");
  const table = within(await screen.findByRole("table"));
  const rows = table.getAllByRole("row").slice(2);
  expect(rows.map((row) => within(row).queryByText(words.stays))).toEqual([
    expect.anything(),
    null,
    null,
  ]);
  expect(rows[2]).toHaveTextContent(words.deleteInFace);
  expect(rows[2]).toHaveTextContent(text.pixels(4000, 3000));
  expect(
    table.getByRole("link", { name: words.openFile("Trip/3.jpg") }),
  ).toHaveAttribute("href", "/similar/12/photos/13");
  screen.getByText(new RegExp(words.totals(1, 3, 2, "9 MB")));
  screen.getByText(new RegExp(words.uploadsAmongThem(1)));
  screen.getByText(/^Photo folders last checked: Dec 30, 2026/);
  for (const note of Object.values(words.notes)) screen.getByText(note);
  const download = screen.getByRole("link", { name: words.download });
  expect(download).toHaveAttribute("href", "/api/lookalikes/report.csv");
  expect(download).toHaveAttribute("download");
});

test("the report has pages, and can be empty", async () => {
  const many = { ...report, pages: 2, checked_at: null };
  answers["/api/lookalikes/report?page=1"] = many;
  answers["/api/lookalikes/report?page=2"] = {
    ...{ ...report, groups: 0, items: [] },
  };
  open("/similar/report");
  await screen.findByText(words.neverChecked);
  fireEvent.click(button(words.nextPage));
  await screen.findByText(words.nothingToReport);
  expect(window.location.search).toBe("?page=2");
  expect(screen.queryByRole("link", { name: words.download })).toBeNull();
});
