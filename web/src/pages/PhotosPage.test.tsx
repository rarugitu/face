import {
  createEvent,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { expect, test, vi } from "vitest";
import type { Account, Upload } from "../api";
import { Messages } from "../parts/Messages";
import { text } from "../text/en";
import { PhotosPage } from "./PhotosPage";

const onLoggedOut = vi.fn();

/** A small server that keeps what it is given, and refuses files as told. */
function open(
  refuse: Record<string, number> = {},
  role: Account["role"] = "owner",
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
        });
      return Response.json({ id: 1, already_there });
    }
    if (options?.method === "DELETE") {
      const id = Number(url.pathname.split("/").at(-1));
      uploads = uploads.filter((upload) => upload.id !== id);
      return new Response(null, { status: 204 });
    }
    return Response.json({ count: uploads.length, uploads });
  }
  const server = vi.fn((address: string, options?: RequestInit) =>
    Promise.resolve(answer(address, options)),
  );
  vi.stubGlobal("fetch", server);
  render(
    <Messages>
      <PhotosPage account={{ name: "Anna", role }} onLoggedOut={onLoggedOut} />
    </Messages>,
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

test("only the owner can delete", async () => {
  open({}, "family");
  choose(photo("one.jpg"));
  await screen.findByText("one.jpg");
  expect(
    screen.queryByRole("button", { name: text.deletePhoto("one.jpg") }),
  ).not.toBeInTheDocument();
});

test("returns to the login page when the login has ended", async () => {
  open({ "one.jpg": 401 });
  choose(photo("one.jpg"), photo("two.jpg"));
  await vi.waitFor(() => {
    expect(onLoggedOut).toHaveBeenCalledOnce();
  });
});
