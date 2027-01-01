import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type { PhotoCopy, PhotoDetails } from "../api";
import { text } from "../text";
import { MayChange } from "./mayChange";
import { PhotoCopies } from "./PhotoCopies";

const file = (name: string, folder: string | null, missing = false) => ({
  ...{ name, folder, missing },
});
const small: PhotoCopy = {
  ...{ id: 6, width: 2000, height: 1500, shown: false },
  ...{ kind: "photo", length_ms: null },
  files: [file("one.jpg", "export"), file("two.jpg", "", true)],
};
const uploaded: PhotoCopy = {
  ...{ id: 7, width: 1000, height: 750, shown: false },
  ...{ kind: "photo", length_ms: null },
  files: [file("three", null)],
};
const photo: PhotoDetails = {
  ...{ id: 5, width: 4000, height: 3000, taken_at: null },
  ...{ kind: "photo", length_ms: null },
  ...{ spot: null, place: null, faces: [] },
  files: [file("one.heic", "2023")],
  ...{ shown: true, copies: [small, uploaded], different: [] },
};
const said = {
  ...{ said: 3, photo_id: 9, by: "Eve", by_you: false },
  ...{ at: "2026-03-01T10:00:00Z", may_undo: true },
};

const onOpen = vi.fn();
const onChange = vi.fn();
let status: number;

beforeEach(() => {
  vi.resetAllMocks();
  status = 204;
});

function show(details: Partial<PhotoDetails> = {}, mayChange = true) {
  const send = vi.fn<
    (address: string, options?: RequestInit) => Promise<Response>
  >(() => Promise.resolve(new Response(null, { status })));
  vi.stubGlobal("fetch", send);
  render(
    <MayChange value={mayChange}>
      <PhotoCopies
        photo={{ ...photo, ...details }}
        onOpen={onOpen}
        onChange={onChange}
      />
    </MayChange>,
  );
  return () =>
    send.mock.calls.map(([address, options]) => [options?.method, address]);
}

const inJpeg = `${text.pixels(2000, 1500)}, JPEG`;
const separate = (what: string) =>
  screen.getByRole("button", { name: text.notTheSameAs(what) });

test("lists the copies with their size, format and files", () => {
  show();
  screen.getByText(text.shownOnce(2));
  const [first, second] = screen.getAllByRole("listitem");
  if (!first || !second) throw new Error("The copies are not there");
  expect(first).toHaveTextContent(inJpeg);
  expect(first).toHaveTextContent(text.inFolder("export"));
  expect(first).toHaveTextContent(text.inTopFolder);
  expect(within(first).getAllByText(text.fileMissing)).toHaveLength(1);
  expect(second).toHaveTextContent(text.pixels(1000, 750));
  expect(second).toHaveTextContent(text.inUploads);
  expect(
    within(first).getByRole("img", { name: text.openCopy(inJpeg) }),
  ).toHaveAttribute("src", "/api/photos/6/preview");
});

test("says nothing about a photo without copies", () => {
  show({ copies: [] });
  expect(screen.queryByRole("heading")).toBeNull();
  expect(screen.queryByRole("button")).toBeNull();
});

test("a copy opens to compare it", () => {
  show();
  fireEvent.click(screen.getByRole("button", { name: text.openCopy(inJpeg) }));
  expect(onOpen).toHaveBeenCalledExactlyOnceWith(6);
});

test("someone can say that a copy is another picture", async () => {
  const sent = show();
  fireEvent.click(separate(inJpeg));
  fireEvent.click(separate(inJpeg)); // twice by mistake
  const answer = await screen.findByText(text.shownBoth);
  expect(answer).toHaveFocus();
  expect(sent()).toEqual([["POST", "/api/photos/6/different"]]);
  expect(onChange).toHaveBeenCalledOnce();
});

test("a copy that lists leave out can be separated from its own page", async () => {
  const sent = show({
    ...{ shown: false, id: 6 },
    copies: [{ ...small, id: 5, shown: true }],
  });
  screen.getByText(text.hiddenCopy);
  screen.getByText(text.copyInLists);
  fireEvent.click(separate(inJpeg));
  await screen.findByText(text.shownBoth);
  expect(sent()).toEqual([["POST", "/api/photos/6/different"]]);
});

test("saying so can be undone", async () => {
  const sent = show({ copies: [], different: [said] });
  screen.getByText(/^Eve said that this is another picture, /);
  fireEvent.click(screen.getByRole("button", { name: text.openOther }));
  expect(onOpen).toHaveBeenCalledExactlyOnceWith(9);
  fireEvent.click(screen.getByRole("button", { name: /^Undo: Eve said/ }));
  await screen.findByText(text.differentUndone);
  expect(sent()).toEqual([["DELETE", "/api/photos/5/different/3"]]);
  expect(onChange).toHaveBeenCalledOnce();
});

test("only those who may undo it can", () => {
  show({ copies: [], different: [{ ...said, may_undo: false }] });
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
});

test("visitors only look", () => {
  show({}, false);
  screen.getByRole("button", { name: text.openCopy(inJpeg) });
  expect(screen.queryByText(text.notTheSame)).toBeNull();
  expect(screen.queryByText(text.notTheSameExplanation)).toBeNull();
});

test.each([
  [404, text.copiesChanged, 1],
  [401, text.copiesChanged, 1],
  [500, text.serverProblem, 0],
])("says what went wrong after %i", async (code, message, changes) => {
  status = code;
  show();
  fireEvent.click(separate(inJpeg));
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
  expect(onChange).toHaveBeenCalledTimes(changes);
});
