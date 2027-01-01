import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import type { FolderState, GonePhoto, OneFolder } from "../api";
import { Messages } from "../parts/Messages";
import { text } from "../text";
import { FolderPage } from "./FolderPage";

const quiet: FolderState = {
  connected: true,
  several: false,
  folders: [],
  checking: false,
  checked_at: "2026-01-01T10:00:00Z",
  problem: null,
  files: 2,
  movies: 0,
  waiting: 0,
  movies_waiting: 0,
  per_minute: null,
  gone_count: 0,
  gone_movies: 0,
  gone: [],
  skipped_count: 0,
  skipped: [],
};
const onLoggedOut = vi.fn();
const missing = (id: number, path: string | null): GonePhoto => ({
  ...{ id, path, kind: "photo", missing_since: null },
});

/** Shows the page. Each look at the folder gives the next state, and the last one repeats. */
function open(...states: FolderState[]) {
  const server = vi.fn((address: string, options?: RequestInit) => {
    if (address === "/api/folder/remove") {
      const { ids } = JSON.parse(options?.body as string) as { ids: number[] };
      return Promise.resolve(Response.json({ removed: ids.length }));
    }
    if (address === "/api/folder/forget")
      return Promise.resolve(Response.json({ removed: 38 }));
    if (options?.method === "POST")
      return Promise.resolve(new Response(null, { status: 202 }));
    const state = states.length > 1 ? states.shift() : states[0];
    return Promise.resolve(
      state ? Response.json(state) : new Response(null, { status: 401 }),
    );
  });
  vi.stubGlobal("fetch", server);
  render(
    <Messages>
      <FolderPage onLoggedOut={onLoggedOut} />
    </Messages>,
  );
  return server;
}

const one: OneFolder = {
  id: 1,
  name: "Family",
  connected: true,
  checking: false,
  checked_at: "2026-01-01T10:00:00Z",
  problem: null,
  files: 312,
  movies: 0,
  waiting: 0,
  only_here: null,
  only_here_movies: null,
};
const off: OneFolder = { ...one, id: 2, name: "Zdjęcia Anny", files: 40 };
const several: FolderState = { ...quiet, several: true, folders: [one, off] };

test("says of each folder how many photos it has and what is wrong", async () => {
  const never: OneFolder = { ...one, id: 3, name: "Tom", files: 0 };
  open({
    ...several,
    problem: "unavailable",
    folders: [
      one,
      { ...off, problem: "unavailable", waiting: 5 },
      { ...never, problem: "empty" },
    ],
  });
  const [family, anna, tom] = await screen.findAllByRole("listitem");
  expect(family).toHaveTextContent(/^FamilyPhotos: 312\.$/);
  expect(anna).toHaveTextContent(
    "Zdjęcia AnnyPhotos: 40. Waiting to be scanned: 5.",
  );
  expect(anna).toHaveTextContent(text.oneFolderProblems.unavailable);
  expect(tom).toHaveTextContent(text.oneFolderProblems.alwaysEmpty);
  expect(
    screen.queryByText(text.folderProblems.unavailable),
  ).not.toBeInTheDocument();
});

test("says how many movies a folder has", async () => {
  const both = { ...one, movies: 12, waiting: 5 };
  const old = { ...off, connected: false, only_here: 3, only_here_movies: 1 };
  open({ ...several, folders: [both, old] });
  const [family, anna] = await screen.findAllByRole("listitem");
  expect(family).toHaveTextContent(
    "FamilyPhotos: 300. Movies: 12. Waiting to be scanned: 5.",
  );
  expect(anna).toHaveTextContent("Only in this folder: 2 photos and 1 movie.");
});

test("without any folder of the NAS, says where to read on", async () => {
  open({ ...several, connected: false, folders: [] });
  await screen.findByText(text.foldersNotConnected);
});

test("removes a folder that was disconnected only after asking", async () => {
  const old = { ...off, connected: false, only_here: 38 };
  const server = open({ ...several, folders: [one, old] }, several);
  const button = { name: text.removeFolder("Zdjęcia Anny") };
  fireEvent.click(await screen.findByRole("button", button));
  const dialog = within(screen.getByRole("dialog"));
  dialog.getByText(text.removeFolderExplanation(38));
  expect(server).toHaveBeenCalledTimes(1);
  fireEvent.click(dialog.getByRole("button", { name: text.remove }));
  await screen.findByText(text.removed(38));
  expect(server).toHaveBeenCalledWith(
    "/api/folder/forget",
    expect.objectContaining({ body: JSON.stringify({ id: 2 }) }),
  );
  expect(screen.queryByRole("button", button)).not.toBeInTheDocument();
});

test("a folder is not removed while others are being checked", async () => {
  const old = { ...off, connected: false, only_here: 38 };
  open({ ...several, checking: true, folders: [one, old] });
  await screen.findByText(text.goneWait);
  expect(
    screen.queryByRole("button", { name: text.removeFolder(old.name) }),
  ).not.toBeInTheDocument();
});

test("a missing photo may have moved to a folder that is not checked yet", async () => {
  const gone = [missing(7, "Family/one.jpg")];
  open({ ...several, checking: true, gone, gone_count: 1 });
  await screen.findByText(text.goneWait);
  expect(
    screen.queryByRole("button", { name: text.removeAll }),
  ).not.toBeInTheDocument();
});

test("a missing photo may have moved to a folder that is off", async () => {
  const gone = [missing(7, "Family/one.jpg")];
  open({ ...several, problem: "unavailable", gone, gone_count: 1 });
  await screen.findByText(text.goneMaybeMoved);
});

test("explains how to connect a folder", async () => {
  open({ ...quiet, connected: false });
  await screen.findByText(text.folderNotConnected);
  expect(screen.queryByRole("button")).not.toBeInTheDocument();
});

test.each(["unavailable", "empty"] as const)(
  "says that nothing changed when the folder is %s",
  async (problem) => {
    open({ ...quiet, problem });
    await screen.findByText(text.folderProblems[problem]);
  },
);

test("follows a check until it is done", async () => {
  const server = open(
    quiet,
    { ...quiet, checking: true },
    { ...quiet, files: 3 },
  );
  fireEvent.click(
    await screen.findByRole("button", { name: text.checkFolder }),
  );
  await screen.findByText(text.folderChecking);
  await screen.findByText(text.folderFiles(3, 0), {}, { timeout: 5000 });
  expect(server).toHaveBeenCalledWith("/api/folder/check", expect.anything());
}, 10_000);

test("follows the scan until nothing is waiting", async () => {
  open({ ...quiet, waiting: 1 }, quiet);
  await screen.findByText(text.folderFiles(2, 1));
  await screen.findByText(text.folderFiles(2, 0), {}, { timeout: 5000 });
}, 10_000);

test("says how fast the scan is and how long it takes", async () => {
  open({ ...quiet, files: 1200, waiting: 21, per_minute: 9.6 });
  await screen.findByText(
    "In the folder: 1,200 photos. Waiting to be scanned: 21. About 10 photos a minute, about 2 minutes left.",
  );
});

test("counts only photos in the time that is left", async () => {
  open({ ...quiet, files: 30, waiting: 22, movies_waiting: 2, per_minute: 10 });
  await screen.findByText(
    `${text.folderFiles(30, 22)} ${text.scanSpeed(10, 20)} ${text.moviesWaiting(2, true)}`,
  );
});

test("does not guess how long the scan takes without the folder", async () => {
  open({ ...quiet, waiting: 21, per_minute: 9.6, problem: "unavailable" });
  await screen.findByText(text.folderFiles(2, 21));
});

test.each([
  [0.5, 1, "Less than 1 photo a minute, about 2 minutes left."],
  [1, 1, "About 1 photo a minute, about 1 minute left."],
  [300, 20, "About 300 photos a minute, less than a minute left."],
  [30, 20_000, "About 30 photos a minute, about 11 hours left."],
])("%f photos a minute with %i waiting: %s", (speed, waiting, expected) => {
  expect(text.scanSpeed(speed, waiting)).toBe(expected);
});

test("removes a missing photo only after asking", async () => {
  const gone = [
    { ...missing(7, "summer/one.jpg"), missing_since: "2026-01-01T10:00:00Z" },
    missing(8, null),
  ];
  const server = open({ ...quiet, gone, gone_count: 2 }, quiet);
  const button = { name: text.removePhoto("summer/one.jpg") };
  fireEvent.click(await screen.findByRole("button", button));
  const dialog = within(screen.getByRole("dialog"));
  dialog.getByText(text.removeExplanation(1));
  fireEvent.click(dialog.getByRole("button", { name: text.cancel }));
  expect(server).toHaveBeenCalledTimes(1);

  fireEvent.click(screen.getByRole("button", button));
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: text.remove,
    }),
  );
  await screen.findByText(text.removed(1));
  expect(server).toHaveBeenCalledWith(
    "/api/folder/remove",
    expect.objectContaining({ body: JSON.stringify({ ids: [7] }) }),
  );
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("counts missing movies, and the removed ones, as movies", async () => {
  const movie: GonePhoto = { ...missing(7, "summer/one.mp4"), kind: "movie" };
  const gone = [movie, missing(8, "summer/two.jpg")];
  open({ ...quiet, movies: 1, gone, gone_count: 2, gone_movies: 1 }, quiet);
  await screen.findByText("In the folder: 1 photo and 1 movie.");
  screen.getByRole("heading", { name: "Missing photos and movies (2)" });
  fireEvent.click(
    screen.getByRole("button", { name: text.removePhoto("summer/one.mp4") }),
  );
  const dialog = within(screen.getByRole("dialog"));
  dialog.getByText(/^This removes 1 movie from your library/);
  fireEvent.click(dialog.getByRole("button", { name: text.remove }));
  await screen.findByText("1 movie was removed.");
});

test("lists skipped files with the reason", async () => {
  const skipped = [{ path: "notes.txt", reason: "unsupported" }];
  open({ ...quiet, skipped, skipped_count: 1 });
  await screen.findByText("notes.txt");
  expect(
    screen.getByText("Not a kind of photo or movie that Face can read"),
  ).toBeInTheDocument();
});

test("returns to the login page when the login has ended", async () => {
  open();
  await vi.waitFor(() => {
    expect(onLoggedOut).toHaveBeenCalled();
  });
});
