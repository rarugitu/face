import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import type { FaceDetails, OriginalProblem, PhotoDetails } from "../api";
import { text } from "../text/en";
import { PhotoViewer } from "./PhotoViewer";

const anna = { id: 7, name: "Anna <b>" };
const face = (
  id: number,
  left: number,
  person: FaceDetails["person"],
): FaceDetails => ({
  id,
  left,
  top: 0.25,
  right: left + 0.125,
  bottom: 0.5,
  person,
});

const photo: PhotoDetails = {
  id: 5,
  width: 3000,
  height: 4000,
  taken_at: "2023-07-01T12:30:05",
  spot: { x: 0.5554, y: 0.3388 },
  place: { town: "Old Town", city: "Kraków", country: "PL" },
  files: [
    { name: "<i>a.jpg", folder: "2023/Trip", missing: false },
    { name: "b.jpg", folder: "", missing: true },
    { name: "c.jpg", folder: null, missing: false },
  ],
  faces: [face(1, 0.125, { id: 8, name: null }), face(2, 0.5, anna)],
  shown: true,
  copies: [],
  different: [],
};

let details: PhotoDetails | number;
let problem: OriginalProblem | null;
const onMove = vi.fn();
const onClose = vi.fn();
const onLoggedOut = vi.fn();

beforeEach(() => {
  details = photo;
  problem = null;
  vi.restoreAllMocks();
  vi.resetAllMocks();
});

function open(options: Partial<Parameters<typeof PhotoViewer>[0]> = {}) {
  vi.stubGlobal(
    "fetch",
    vi.fn((address: string) => {
      if (address.endsWith("/state"))
        return Promise.resolve(Response.json({ problem }));
      return Promise.resolve(
        typeof details === "number"
          ? new Response(null, { status: details })
          : Response.json(details),
      );
    }),
  );
  return render(
    <PhotoViewer
      id={5}
      previous={4}
      next={6}
      onMove={onMove}
      onClose={onClose}
      onLoggedOut={onLoggedOut}
      {...options}
    />,
    { wrapper: MemoryRouter },
  );
}

const picture = () =>
  screen.findByRole("img", {
    name: text.photoAndFaces("Photo from July 1, 2023", ["Anna <b>"], 1),
  });
const press = (key: string, options = {}) =>
  fireEvent.keyDown(document.body, { key, ...options });
const fullImage = () =>
  document.querySelector<HTMLImageElement>('img[src$="/full"]');
const fullButton = () => screen.getByRole("button", { name: text.fullSize });

test("shows when, where and in which files the photo is", async () => {
  open();
  await picture();
  screen.getByText("July 1, 2023 at 12:30 PM");
  screen.getByText(text.near(["Old Town", "Kraków", "Poland"]));
  screen.getByText("<i>a.jpg");
  screen.getByText(text.inFolder("2023/Trip"));
  screen.getByText(text.inTopFolder);
  screen.getByText(text.inUploads);
  expect(screen.getAllByText(text.fileMissing)).toHaveLength(1);
  screen.getByText(text.pixels(3000, 4000));
  expect(document.title).toBe(text.pageTitle("Photo from July 1, 2023"));
});

test("the place leads to the map, if there is one", async () => {
  open();
  await picture();
  const place = text.near(["Old Town", "Kraków", "Poland"]);
  const link = screen.getByRole("link", { name: place });
  // The state of the browser's history says where, and never the address.
  expect(link).toHaveAttribute("href", "/location");
  expect(link).toHaveAttribute("title", text.showOnMap);
});

test("a photo at sea is on the map, and one without a location is not", async () => {
  details = { ...photo, place: null };
  const { unmount } = open();
  await picture();
  screen.getByRole("link", { name: text.noTownNearby });
  unmount();
  details = { ...photo, place: null, spot: null };
  open();
  await picture();
  screen.getByText(text.noLocation);
  expect(screen.queryByRole("link", { name: text.noLocation })).toBeNull();
});

test("says what is not known", async () => {
  details = { ...photo, taken_at: null, place: null, files: [], faces: [] };
  open();
  await screen.findByRole("img", { name: text.photoWithoutDate });
  screen.getByText(text.withoutDate);
  screen.getByText(text.noTownNearby);
  screen.getByText(text.noFile);
  screen.getByText(text.noFaces);
});

test("outlines and names the faces, until that is turned off", async () => {
  open();
  await picture();
  const outlines = [...document.querySelectorAll<HTMLElement>(".outline")];
  expect(outlines.map((outline) => outline.textContent)).toEqual([
    "1",
    "Anna <b>",
  ]);
  const { left, top, width, height } = outlines[1]?.style ?? {};
  expect([left, top, width, height]).toEqual(["50%", "25%", "12.5%", "25%"]);

  const button = screen.getByRole("button", { name: text.outlineFaces });
  expect(button).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(button);
  expect(document.querySelector(".outline")).toBeNull();
  expect(button).toHaveAttribute("aria-pressed", "false");
  // The list keeps the names.
  screen.getByText("Anna <b>");
  screen.getByText(text.unnamedFace(1));
});

test("faces can get actions", async () => {
  open({ faceActions: ({ id }) => <button type="button">{id}</button> });
  await picture();
  const list = within(screen.getByRole("list"));
  const item = list.getByText("Anna <b>").closest("li");
  if (!item) throw new Error("The face is not in a list");
  within(item).getByRole("button", { name: "2" });
});

test("arrow keys move and Escape closes", async () => {
  open();
  await picture();
  press("ArrowRight");
  expect(onMove).toHaveBeenLastCalledWith(6);
  press("ArrowLeft");
  expect(onMove).toHaveBeenLastCalledWith(4);
  press("ArrowLeft", { altKey: true }); // goes back in the browser
  expect(onMove).toHaveBeenCalledTimes(2);
  press("Escape");
  expect(onClose).toHaveBeenCalledOnce();
  screen.getByText(text.viewerKeys);
});

test("stops at both ends of the list", async () => {
  open({ previous: null, next: undefined });
  await picture();
  press("ArrowRight");
  press("ArrowLeft");
  const next = screen.getByRole("button", { name: text.nextPhoto });
  expect(next).toHaveAttribute("aria-disabled", "true");
  fireEvent.click(next);
  expect(onMove).not.toHaveBeenCalled();
});

test("keys belong to a dialog on top of the viewer", async () => {
  open({
    faceActions: () => (
      <dialog open>
        <button type="button">{text.cancel}</button>
      </dialog>
    ),
  });
  await picture();
  const [inside] = screen.getAllByRole("button", { name: text.cancel });
  if (!inside) throw new Error("There is no dialog");
  fireEvent.keyDown(inside, { key: "ArrowRight" });
  fireEvent.keyDown(inside, { key: "Escape" });
  expect(onMove).not.toHaveBeenCalled();
  expect(onClose).not.toHaveBeenCalled();
});

test("in full size, the arrow keys look around and Escape goes back", async () => {
  open();
  await picture();
  expect(fullImage()).toBeNull();
  fireEvent.click(fullButton());
  const image = fullImage();
  if (!image) throw new Error("The full size is not shown");
  screen.getByText(text.loadingFullSize);
  fireEvent.load(image);
  expect(screen.queryByText(text.loadingFullSize)).not.toBeInTheDocument();

  const area = screen.getByRole("group", { name: text.photoArea });
  // The middle of the photo, because nothing has a size here.
  expect([area.scrollLeft, area.scrollTop]).toEqual([1500, 2000]);
  press("ArrowRight");
  press("ArrowDown");
  expect([area.scrollLeft, area.scrollTop]).toEqual([1620, 2120]);
  fireEvent.pointerDown(image, {
    ...{ pointerType: "mouse", button: 0, clientX: 100, clientY: 100 },
  });
  fireEvent.pointerMove(window, { buttons: 1, clientX: 70, clientY: 60 });
  expect([area.scrollLeft, area.scrollTop]).toEqual([1650, 2160]);
  expect(onMove).not.toHaveBeenCalled();

  press("Escape");
  expect(onClose).not.toHaveBeenCalled();
  expect(fullImage()).toBeNull();
});

test.each(["folder_off", "no_access", "changed", "gone"] as const)(
  "explains why there is no original: %s",
  async (reason) => {
    problem = reason;
    open();
    await picture(); // the preview still works
    await screen.findByText(text.originalProblems[reason]);
    const download = screen.getByRole("link", { name: text.download });
    expect(download).toHaveAttribute("aria-disabled", "true");
    expect(fireEvent.click(download)).toBe(false);
    fireEvent.click(fullButton());
    expect(fullImage()).toBeNull();
  },
);

test("explains it when the full size fails later", async () => {
  open();
  await picture();
  for (const [reason, message] of [
    [null, text.cannotBeShown],
    ["folder_off", text.originalProblems.folder_off],
  ] as const) {
    fireEvent.click(fullButton());
    problem = reason;
    const image = fullImage();
    if (!image) throw new Error("The full size is not shown");
    fireEvent.error(image);
    await screen.findByText(message);
    expect(fullImage()).toBeNull();
  }
});

test("the original can be downloaded", async () => {
  open();
  await picture();
  const link = screen.getByRole("link", { name: text.download });
  expect(link).toHaveAttribute("href", "/api/photos/5/original");
  expect(link).toHaveAttribute("download");
});

test("an unknown photo says so, and other problems can be tried again", async () => {
  details = 404;
  const { unmount } = open();
  expect(await screen.findByRole("alert")).toHaveTextContent(text.unknownPhoto);
  unmount();
  details = 500;
  open();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    text.serverProblem,
  );
  details = photo;
  fireEvent.click(screen.getByRole("button", { name: text.tryAgain }));
  await picture();
});

test("returns to the login page when the login has ended", async () => {
  details = 401;
  open();
  await vi.waitFor(() => {
    expect(onLoggedOut).toHaveBeenCalledOnce();
  });
});

test("opens a copy, and closing it returns to the photo in the list", async () => {
  const copy = { width: 300, height: 400, shown: false, files: [] };
  details = { ...photo, copies: [{ ...copy, id: 15 }] };
  const link = document.createElement("a");
  link.id = "photo-5";
  link.href = "/photos/5";
  document.body.append(link);
  open();
  const name = text.openCopy(text.pixels(300, 400));
  fireEvent.click(await screen.findByRole("button", { name }));
  expect(onMove).toHaveBeenCalledExactlyOnceWith(15);
  expect(screen.getByRole("region")).toHaveFocus();
  cleanup();

  const shown = { ...copy, id: 5, shown: true };
  details = { ...photo, id: 15, shown: false, copies: [shown] };
  open({ id: 15 });
  await screen.findByText(text.hiddenCopy);
  cleanup();
  expect(link).toHaveFocus();
  link.remove();
});

type Place = [x: number, y: number];

/** An area of 300 x 400 around the photo, which is then shown at a tenth of its size. */
async function openOnPhone(
  options: Partial<Parameters<typeof PhotoViewer>[0]> = {},
) {
  vi.spyOn(HTMLElement.prototype, "clientWidth", "get").mockReturnValue(300);
  vi.spyOn(HTMLElement.prototype, "clientHeight", "get").mockReturnValue(400);
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  vi.stubGlobal("devicePixelRatio", 2);
  open(options);
  const image = await picture();
  const area = image.closest<HTMLElement>(".stage");
  const box = image.closest<HTMLElement>(".picture");
  if (!area || !box) throw new Error("The photo is not in its area");
  const finger =
    (type: "Down" | "Move" | "Up" | "Cancel") =>
    (pointerId: number, [clientX, clientY]: Place) =>
      fireEvent[`pointer${type}`](image, {
        ...{ pointerType: "touch", pointerId, clientX, clientY },
      });
  const [down, move] = [finger("Down"), finger("Move")];
  const [up, cancel] = [finger("Up"), finger("Cancel")];
  // React adds the listeners a moment after the photo appears. No finger is that quick.
  await vi.waitFor(() => {
    down(9, [200, 200]);
    move(9, [190, 200]);
    expect(box.style.translate).toBe("-10px");
  });
  cancel(9, [190, 200]);
  return { area, box, down, move, up, cancel };
}

test("a finger swipes to other photos", async () => {
  const { box, down, move, up, cancel } = await openOnPhone();
  screen.getByText(text.viewerFingers);
  down(1, [250, 200]);
  move(1, [150, 205]);
  expect(box.style.translate).toBe("-100px"); // follows the finger
  up(1, [150, 205]);
  expect(onMove).toHaveBeenLastCalledWith(6);
  expect(box.style.translate).toBe("");
  down(2, [100, 200]);
  up(2, [200, 200]);
  expect(onMove).toHaveBeenLastCalledWith(4);

  onMove.mockClear();
  down(3, [10, 200]); // the browser goes back with this one
  up(3, [200, 200]);
  down(4, [250, 200]);
  move(4, [240, 200]);
  cancel(4, [100, 200]); // the browser scrolls with this one
  expect(onMove).not.toHaveBeenCalled();
  expect(box.style.translate).toBe("");
});

test("two fingers zoom in and out, and one moves the photo", async () => {
  const { area, box, down, move, up } = await openOnPhone();
  down(1, [100, 200]);
  down(2, [200, 200]);
  move(1, [50, 200]);
  move(2, [250, 200]);
  expect(box.style.scale).toBe("2");
  expect(fullImage()).toBeNull();
  up(1, [50, 200]);
  up(2, [250, 200]);
  expect(fullImage()).not.toBeNull();
  expect(onMove).not.toHaveBeenCalled();
  expect(box.style.scale).toBe("");
  expect(box.style.getPropertyValue("--scale")).toBe("0.2");
  // The middle of the photo was between the fingers, and still is.
  expect([area.scrollLeft, area.scrollTop]).toEqual([150, 200]);

  down(3, [150, 200]);
  move(3, [100, 170]);
  up(3, [100, 170]);
  expect([area.scrollLeft, area.scrollTop]).toEqual([200, 230]);
  expect(onMove).not.toHaveBeenCalled();

  down(4, [50, 200]);
  down(5, [250, 200]);
  move(4, [125, 200]);
  move(5, [175, 200]);
  up(4, [125, 200]);
  up(5, [175, 200]);
  expect(fullImage()).toBeNull();
});

test("nothing happens when the browser takes over from two fingers", async () => {
  const { box, down, move, cancel } = await openOnPhone();
  down(1, [100, 200]);
  down(2, [200, 200]);
  move(2, [290, 200]);
  cancel(1, [100, 200]);
  cancel(2, [290, 200]);
  expect(box.style.scale).toBe("");
  expect(fullImage()).toBeNull();
});

test("the full size starts smaller on a phone than on a computer", async () => {
  const { box } = await openOnPhone();
  fireEvent.click(fullButton());
  expect(box.style.getPropertyValue("--scale")).toBe("0.5");
});

test("two fingers do nothing without an original", async () => {
  problem = "gone";
  const { box, down, move, up } = await openOnPhone();
  await screen.findByText(text.originalProblems.gone);
  down(1, [100, 200]);
  down(2, [200, 200]);
  move(2, [290, 200]);
  up(1, [100, 200]);
  up(2, [290, 200]);
  expect(box.style.scale).toBe("");
  expect(fullImage()).toBeNull();
});
