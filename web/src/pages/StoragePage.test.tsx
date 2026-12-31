import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type { BackupState, Space } from "../api";
import { App } from "../App";
import { text } from "../text/en";

const GOOD: BackupState = {
  nightly: true,
  warning: null,
  problem: null,
  good_at: "2026-12-30T12:30:00Z",
  good_size: 34_000_000,
};
const SPACE: Space = {
  folder: 81_400_000_000,
  uploads: 0,
  previews: 5_960_000_000,
  database: 212_000_000,
};

function open(
  path: string,
  backup: BackupState,
  space = SPACE,
  role = "owner",
) {
  window.history.replaceState(null, "", path);
  const account = { name: "Someone", role };
  const answers: Record<string, unknown> = {
    "/api/session": { needs_setup: false, account },
    "/api/backup": backup,
    "/api/space": space,
  };
  vi.stubGlobal(
    "fetch",
    vi.fn((address: string) =>
      address in answers
        ? Promise.resolve(Response.json(answers[address]))
        : Promise.reject(new TypeError("Failed to fetch")),
    ),
  );
  render(<App />);
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
});

test("shows the last good backup and the space", async () => {
  open("/storage", GOOD);
  await screen.findByText(/^Last good backup: Dec 30, 2026.*Its size is 34 MB/);
  expect(screen.getAllByRole("listitem").map((one) => one.textContent)).toEqual(
    [
      "Photos in the folder: 81.4 GB",
      "Uploads: Nothing",
      "Previews: 6.0 GB",
      "Database: 212 MB",
    ],
  );
});

test("says when nobody has counted the previews yet", async () => {
  open("/storage", GOOD, { ...SPACE, previews: null });
  await screen.findByText("Previews: Not counted yet");
});

test("every page warns the owner when the last backup failed", async () => {
  open("/people", { ...GOOD, warning: "failed", problem: "folder" });
  const warning = await screen.findByText(/The last nightly backup failed/);
  expect(warning).toHaveTextContent(text.backupProblems.folder);
  expect(warning).toHaveTextContent("Last good backup: Dec 30, 2026");
  fireEvent.click(screen.getByRole("link", { name: text.aboutBackup }));
  await screen.findByRole("heading", { name: text.nightlyBackup });
  expect(screen.getAllByText(/The last nightly backup failed/)).toHaveLength(1);
});

test("warns when there was never a backup", async () => {
  const never = { ...GOOD, warning: "never", good_at: null } as const;
  open("/people", never);
  await screen.findByText(new RegExp(text.backupWarnings.never));
});

test("does not warn without nightly backups", async () => {
  open("/storage", { ...GOOD, nightly: false, good_at: null });
  await screen.findByText(text.noNightlyBackup);
  expect(screen.queryByText(new RegExp(text.noGoodBackup))).toBeNull();
});

test("only the owner hears about backups", async () => {
  const problem = { warning: "failed", problem: "failed" } as const;
  open("/people", { ...GOOD, ...problem }, SPACE, "family");
  await screen.findByRole("heading", { name: text.people });
  expect(fetch).not.toHaveBeenCalledWith("/api/backup", expect.anything());
  expect(screen.queryByRole("link", { name: text.storage })).toBeNull();
});
