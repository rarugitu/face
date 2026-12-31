import { fireEvent, render, screen, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import type { FolderState } from "../api";
import { Messages } from "../parts/Messages";
import { text } from "../text/en";
import { FolderPage } from "./FolderPage";

const quiet: FolderState = {
  connected: true,
  checking: false,
  checked_at: "2026-01-01T10:00:00Z",
  problem: null,
  files: 2,
  waiting: 0,
  per_minute: null,
  gone_count: 0,
  gone: [],
  skipped_count: 0,
  skipped: [],
};
const onLoggedOut = vi.fn();

/** Shows the page. Each look at the folder gives the next state, and the last one repeats. */
function open(...states: FolderState[]) {
  const server = vi.fn((address: string, options?: RequestInit) => {
    if (address === "/api/folder/remove") {
      const { ids } = JSON.parse(options?.body as string) as { ids: number[] };
      return Promise.resolve(Response.json({ removed: ids.length }));
    }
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
    "Photos in the folder: 1200. Waiting to be scanned: 21. About 10 photos a minute, about 2 minutes left.",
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
    { id: 7, path: "summer/one.jpg", missing_since: "2026-01-01T10:00:00Z" },
    { id: 8, path: null, missing_since: null },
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

test("lists skipped files with the reason", async () => {
  const skipped = [{ path: "notes.txt", reason: "unsupported" }];
  open({ ...quiet, skipped, skipped_count: 1 });
  await screen.findByText("notes.txt");
  expect(
    screen.getByText("Not a kind of photo that Face can read"),
  ).toBeInTheDocument();
});

test("returns to the login page when the login has ended", async () => {
  open();
  await vi.waitFor(() => {
    expect(onLoggedOut).toHaveBeenCalled();
  });
});
