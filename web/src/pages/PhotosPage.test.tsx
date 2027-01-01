import {
  createEvent,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import type { ScanProgress, Upload } from "../api";
import { Messages } from "../parts/Messages";
import { text } from "../text";
import { PhotosPage } from "./PhotosPage";

const onLoggedOut = vi.fn();

const quiet: ScanProgress = {
  total: 0,
  done: 0,
  waiting: 0,
  movies_waiting: 0,
  per_minute: null,
  skipped: 0,
  checking: false,
  comparing: false,
  problem: null,
  problem_folders: [],
  photos: 0,
  movies: 0,
  faces: 0,
};

const listed = (id: number | undefined) =>
  id === undefined
    ? null
    : { id, taken_at: null, kind: "photo", length_ms: null, copies: 0 };

/** What the scanner has done so far. */
let library: {
  progress: ScanProgress;
  photos: number[];
  uploadState: Partial<Upload>;
};
beforeEach(() => {
  library = { progress: quiet, photos: [], uploadState: {} };
});

/** A small server that keeps what it is given, and refuses files as told. */
function open(
  refuse: Record<string, number> = {},
  isOwner = true,
  address = "/",
) {
  let uploads: Upload[] = [];
  let nextId = 1;
  function answer(address: string, options?: RequestInit): Response {
    const url = new URL(address, "http://face.test");
    if (options?.method === "POST") {
      const name = url.searchParams.get("name") ?? "";
      const refusal = refuse[name];
      if (refusal) return new Response(null, { status: refusal });
      const already_there = uploads.some((upload) => upload.name === name);
      if (!already_there)
        uploads.unshift({
          id: nextId++,
          name,
          taken_at: null,
          state: "waiting",
          reason: null,
          may_delete: isOwner,
        });
      return Response.json({ id: 1, already_there });
    }
    if (options?.method === "DELETE") {
      const id = Number(url.pathname.split("/").at(-1));
      uploads = uploads.filter((upload) => upload.id !== id);
      return new Response(null, { status: 204 });
    }
    if (url.pathname === "/api/scan") return Response.json(library.progress);
    const [, id, part] = /^\/api\/photos\/(\d+)(.*)$/.exec(url.pathname) ?? [];
    if (id && part === "/neighbours")
      return Response.json({
        newer: listed(library.photos.findLast((other) => other > Number(id))),
        older: listed(library.photos.find((other) => other < Number(id))),
      });
    if (id && part === "/original/state")
      return Response.json({ problem: null });
    if (id)
      return Response.json({
        ...{ ...listed(Number(id)), width: 4, height: 3 },
        ...{ spot: null, place: null, files: [], faces: [] },
        ...{ shown: true, copies: [], different: [] },
      });
    if (url.pathname === "/api/photos") {
      const before = Number(url.searchParams.get("before") ?? Infinity);
      const older = library.photos.filter((id) => id < before);
      return Response.json({
        photos: older.slice(0, 60).map(listed),
        has_older: older.length > 60,
      });
    }
    return Response.json({
      count: uploads.length,
      uploads: uploads.map((upload) => ({ ...upload, ...library.uploadState })),
    });
  }
  const server = vi.fn((address: string, options?: RequestInit) =>
    Promise.resolve(answer(address, options)),
  );
  vi.stubGlobal("fetch", server);
  render(
    <MemoryRouter initialEntries={[address]}>
      <Messages>
        <PhotosPage onLoggedOut={onLoggedOut} />
      </Messages>
    </MemoryRouter>,
  );
  return server;
}

const photo = (name: string) => new File(["photo"], name);

function choose(...files: File[]) {
  fireEvent.change(screen.getByLabelText(text.addPhotos), {
    target: { files },
  });
}

test("uploads the chosen photos and lists them", async () => {
  open();
  choose(photo("one.jpg"), photo("two & three.jpg"));
  await screen.findByText(text.uploaded(2, 0));
  expect(await screen.findByText("two & three.jpg")).toBeInTheDocument();
  expect(screen.getByText("one.jpg")).toBeInTheDocument();
});

test("uploads photos dropped on the page", async () => {
  open();
  const drop = createEvent.drop(document.body, {
    dataTransfer: { types: ["Files"], files: [photo("one.jpg")] },
  });
  fireEvent(document.body, drop);
  expect(drop.defaultPrevented).toBe(true);
  expect(await screen.findByText("one.jpg")).toBeInTheDocument();
});

test("says which photos were refused and why, and uploads the rest", async () => {
  open({ "notes.jpg": 415, "broken.jpg": 422 });
  choose(photo("notes.jpg"), photo("good.jpg"), photo("broken.jpg"));
  await screen.findByText(text.uploaded(1, 0));
  const problems = within(screen.getByRole("alert"));
  problems.getByText("notes.jpg");
  problems.getByText("Not a kind of photo that Face can read");
  problems.getByText("broken.jpg");
  problems.getByText("Damaged");
});

test("does not send files that are too large", async () => {
  const server = open();
  const large = photo("large.jpg");
  Object.defineProperty(large, "size", { value: 301 * 1024 * 1024 });
  choose(large);
  await screen.findByText("large.jpg");
  expect(server).not.toHaveBeenCalledWith(
    expect.anything(),
    expect.objectContaining({ method: "POST" }),
  );
});

test("deletes an upload only after asking", async () => {
  open();
  choose(photo("one.jpg"));
  const button = { name: text.deletePhoto("one.jpg") };
  fireEvent.click(await screen.findByRole("button", button));
  fireEvent.click(screen.getByRole("button", { name: text.cancel }));
  fireEvent.click(screen.getByRole("button", button));
  const dialog = within(screen.getByRole("dialog"));
  dialog.getByText(text.deleteExplanation("one.jpg"));
  fireEvent.click(dialog.getByRole("button", { name: text.delete }));
  await screen.findByText(text.deleted("one.jpg"));
  await vi.waitFor(() => {
    expect(screen.queryByText("one.jpg")).not.toBeInTheDocument();
  });
});

test("says why some photos cannot be deleted", async () => {
  open({}, false);
  choose(photo("one.jpg"));
  await screen.findByText("one.jpg");
  expect(
    screen.queryByRole("button", { name: text.deletePhoto("one.jpg") }),
  ).not.toBeInTheDocument();
  screen.getByText(text.deleteOnlyOwn);
});

test("returns to the login page when the login has ended", async () => {
  open({ "one.jpg": 401 });
  choose(photo("one.jpg"), photo("two.jpg"));
  await vi.waitFor(() => {
    expect(onLoggedOut).toHaveBeenCalledOnce();
  });
});

const shown = () =>
  screen.getAllByRole("img").map((image) => image.getAttribute("src"));

test("says that there are no photos yet", async () => {
  open();
  await screen.findByText(text.noPhotos);
  expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
});

test("does not guess how long movies take", async () => {
  library.progress = {
    ...quiet,
    ...{ total: 3, done: 1, waiting: 2, movies_waiting: 2, per_minute: 12 },
  };
  open();
  expect(
    await screen.findByRole("progressbar", { name: text.scanning }),
  ).toHaveAccessibleDescription(
    `${text.scanned(1, 3)} ${text.moviesWaiting(2, false)} ${text.found(0, 0)}`,
  );
});

test("follows the scan by itself until it is done", async () => {
  library.progress = {
    ...quiet,
    ...{ total: 3, done: 1, waiting: 2, photos: 1, per_minute: 12 },
  };
  library.photos = [1];
  open();
  choose(photo("one.jpg"));
  const bar = await screen.findByRole("progressbar", { name: text.scanning });
  expect(bar).toHaveAttribute("value", "1");
  expect(bar).toHaveAttribute("max", "3");
  expect(bar).toHaveAccessibleDescription(
    `${text.scanned(1, 3)} ${text.scanSpeed(12, 2)} ${text.found(1, 0)}`,
  );
  // Screen readers read this aloud, so it must not hold the numbers.
  const announced = screen.getByText(text.scanning);
  expect(announced).toHaveAttribute("role", "status");
  await screen.findByText(text.scanStates.waiting);

  library.progress = {
    ...quiet,
    ...{ total: 3, done: 2, skipped: 1, photos: 2, faces: 4 },
  };
  library.photos = [2, 1];
  library.uploadState = { state: "skipped", reason: "failed" };
  await screen.findByText(text.scanFinished, {}, { timeout: 5000 });
  expect(screen.queryByRole("progressbar")).not.toBeInTheDocument();
  screen.getByText(`${text.found(2, 4)} ${text.skippedPhotos(1)}`);
  screen.getByText(
    text.skippedBecause(text.skipReasons.failed ?? "no such reason"),
  );
  expect(shown()).toEqual(["/api/photos/2/preview", "/api/photos/1/preview"]);
}, 10_000);

test("hides a copy that is found just after the scan", async () => {
  library.progress = {
    ...quiet,
    total: 2,
    done: 2,
    photos: 2,
    comparing: true,
  };
  library.photos = [2, 1];
  open();
  await screen.findByText(text.found(2, 0), { exact: false });
  expect(shown()).toHaveLength(2);
  library.progress = { ...library.progress, photos: 1, comparing: false };
  library.photos = [1];
  await waitFor(
    () => {
      expect(shown()).toHaveLength(1);
    },
    { timeout: 5000 },
  );
}, 10_000);

test("explains why the scan does not go on without the folder", async () => {
  library.progress = { ...quiet, total: 1, waiting: 1, problem: "unavailable" };
  open();
  await screen.findByText(text.folderProblems.unavailable);
});

test("shows the photos in pages", async () => {
  library.photos = Array.from({ length: 130 }, (_, index) => 130 - index);
  library.progress = { ...quiet, total: 130, done: 130, photos: 130 };
  open();
  await screen.findByText(text.photoPage(1, 3));
  expect(shown()).toHaveLength(60);
  const older = screen.getByRole("button", { name: text.olderPhotos });
  const newer = screen.getByRole("button", { name: text.newerPhotos });
  expect(newer).toHaveAttribute("aria-disabled", "true");

  fireEvent.click(older);
  fireEvent.click(older); // a double click goes one page further, not two
  await vi.waitFor(() => {
    expect(shown()[0]).toBe("/api/photos/70/preview");
  });
  screen.getByText(text.photoPage(2, 3));
  fireEvent.click(older);
  await vi.waitFor(() => {
    expect(shown()).toHaveLength(10);
  });
  expect(older).toHaveAttribute("aria-disabled", "true");
  fireEvent.click(newer);
  await vi.waitFor(() => {
    expect(shown()[0]).toBe("/api/photos/70/preview");
  });
});

/** Which photo the viewer shows. */
async function expectOpen(id: number) {
  await vi.waitFor(() => {
    const picture = within(screen.getByRole("dialog")).getByRole("img");
    expect(picture).toHaveAttribute("src", `/api/photos/${String(id)}/preview`);
  });
}

const linkTo = (id: number) =>
  document.querySelector(`a[href="/photos/${String(id)}"]`);

/** Presses it again until it works, because the neighbours have to be known first. */
async function press(key: string, opens: number) {
  await vi.waitFor(() => {
    expect(
      screen.getByRole("button", {
        name: key === "ArrowRight" ? text.nextPhoto : text.previousPhoto,
      }),
    ).toHaveAttribute("aria-disabled", "false");
  });
  fireEvent.keyDown(document.body, { key });
  await expectOpen(opens);
}

test("opens a photo, moves across pages, and returns to the last one", async () => {
  library.photos = Array.from({ length: 130 }, (_, index) => 130 - index);
  library.progress = { ...quiet, total: 130, done: 130, photos: 130 };
  open();
  await screen.findByText(text.photoPage(1, 3));
  const lastOnPage = linkTo(71);
  if (!lastOnPage) throw new Error("The photo has no link");
  fireEvent.click(lastOnPage);
  await expectOpen(71);
  await press("ArrowRight", 70);
  await screen.findByText(text.photoPage(2, 3));
  await press("ArrowLeft", 71);
  await screen.findByText(text.photoPage(1, 3));
  await press("ArrowRight", 70);
  await vi.waitFor(() => {
    expect(linkTo(70)).toBeInTheDocument();
  });
  fireEvent.keyDown(document.body, { key: "Escape" });
  await vi.waitFor(() => {
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
  expect(linkTo(70)).toHaveFocus();
});

test("a photo opened by its address has neighbours too", async () => {
  library.photos = Array.from({ length: 130 }, (_, index) => 130 - index);
  library.progress = { ...quiet, total: 130, done: 130, photos: 130 };
  open({}, true, "/photos/12");
  await expectOpen(12);
  await press("ArrowRight", 11);
  fireEvent.click(screen.getByRole("button", { name: text.close }));
  await vi.waitFor(() => {
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
  // It is not on the first page, so the keyboard starts at the title.
  expect(screen.getByRole("heading", { level: 1 })).toHaveFocus();
});
