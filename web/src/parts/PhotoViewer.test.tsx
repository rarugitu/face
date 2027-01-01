import {
  cleanup,
  createEvent,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import type { FaceDetails, OriginalProblem, PhotoDetails } from "../api";
import { text } from "../text";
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
  ...{ seen_from_ms: null, seen_at_ms: null, seen_to_ms: null },
  person,
});

const photo: PhotoDetails = {
  id: 5,
  kind: "photo",
  length_ms: null,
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
  return render(viewer(options), { wrapper: MemoryRouter });
}

const viewer = (options: Partial<Parameters<typeof PhotoViewer>[0]> = {}) => (
  <PhotoViewer
    id={5}
    previous={4}
    next={6}
    onMove={onMove}
    onClose={onClose}
    onLoggedOut={onLoggedOut}
    {...options}
  />
);

const picture = () =>
  screen.findByRole("img", {
    name: text.photoAndFaces("Photo from July 1, 2023", ["Anna <b>"], 1),
  });
const press = (key: string, options = {}) =>
  fireEvent.keyDown(document.body, { key, ...options });
const fullImage = () =>
  document.querySelector<HTMLImageElement>('img[src$="/full"]');
/** Those of the open photo, and not of the ones beside it. */
const outlinesShown = () => [
  ...document.querySelectorAll<HTMLElement>(
    ".slide:not([aria-hidden]) .outline",
  ),
];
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
  screen.getByText(text.noFile("photo"));
  screen.getByText(text.noFaces);
});

test("outlines and names the faces, until that is turned off", async () => {
  open();
  await picture();
  const outlines = outlinesShown();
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
  const { kind, length_ms } = photo;
  const size = { width: 300, height: 400 };
  const copy = { ...size, kind, length_ms, shown: false, files: [] };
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
  const strip = { left: 0, width: 300 }; // moved to the left by a glide
  vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(
    function (this: HTMLElement) {
      const left = this.className === "strip" ? strip.left : 0;
      return new DOMRect(left, 0, strip.width, 400);
    },
  );
  // Without gliding, unless a test turns it on.
  const phone = { isCalm: true };
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: phone.isCalm || !query.includes("reduced-motion"),
  }));
  vi.stubGlobal("devicePixelRatio", 2);
  const { rerender } = open(options);
  const image = await picture();
  const area = image.closest<HTMLElement>(".stage");
  const box = image.closest<HTMLElement>(".picture");
  const moving = image.closest<HTMLElement>(".strip");
  if (!area || !box || !moving) throw new Error("The photo is not in its area");
  const finger =
    (type: "Down" | "Move" | "Up" | "Cancel") =>
    (pointerId: number, [clientX, clientY]: Place, time = 0) => {
      const event = createEvent[`pointer${type}`](image, {
        ...{ pointerType: "touch", pointerId, clientX, clientY },
      });
      Object.defineProperty(event, "timeStamp", { value: time });
      fireEvent(image, event);
    };
  const [down, move] = [finger("Down"), finger("Move")];
  const [up, cancel] = [finger("Up"), finger("Cancel")];
  // React adds the listeners a moment after the photo appears. No finger is that quick.
  await vi.waitFor(() => {
    down(9, [200, 200]);
    move(9, [210, 200]); // now it is clear that it goes sideways
    move(9, [220, 200]);
    expect(moving.style.transform).toBe("translateX(10px)");
  });
  cancel(9, [220, 200]);
  return {
    ...{ area, box, down, move, up, cancel, phone, strip, moving },
    show: (next: typeof options) => {
      rerender(viewer({ ...options, ...next }));
    },
  };
}

const slide = (id: number) => {
  const image = document.querySelector<HTMLImageElement>(
    `.slide img[src="/api/photos/${String(id)}/preview"]`,
  );
  return { image, element: image?.closest<HTMLElement>(".slide") };
};

test("a finger swipes to other photos", async () => {
  const { moving, down, move, up } = await openOnPhone();
  screen.getByText(text.viewerFingers);
  down(1, [250, 200]);
  move(1, [240, 200]);
  move(1, [140, 205], 1000);
  expect(moving.style.transform).toBe("translateX(-100px)"); // follows the finger
  expect(onMove).not.toHaveBeenCalled();
  up(1, [140, 205], 2000);
  expect(onMove).toHaveBeenLastCalledWith(6);

  onMove.mockClear();
  cleanup();
  const again = await openOnPhone();
  again.down(2, [100, 200]);
  again.move(2, [110, 200], 10);
  again.up(2, [130, 200], 40); // short but fast
  expect(onMove).toHaveBeenLastCalledWith(4);

  onMove.mockClear();
  cleanup();
  const last = await openOnPhone();
  last.down(3, [10, 200]); // the browser goes back with this one
  last.move(3, [100, 200]);
  last.up(3, [200, 200]);
  last.down(4, [250, 200]);
  last.move(4, [240, 200]);
  last.move(4, [140, 200]);
  last.cancel(4, [100, 200]); // the browser scrolls with this one
  last.down(5, [150, 100]);
  last.move(5, [140, 200]);
  last.move(5, [20, 200]);
  last.up(5, [20, 200]); // started downwards
  last.down(6, [250, 200]);
  last.move(6, [240, 200]);
  last.move(6, [190, 200], 1000);
  last.up(6, [190, 200], 2000); // short and slow
  expect(onMove).not.toHaveBeenCalled();
  expect(last.moving.style.transform).toBe("");
});

test("the photos beside the open one are ready, but only for the eyes", async () => {
  const { show } = await openOnPhone();
  await vi.waitFor(() => {
    expect([4, 6].map((id) => slide(id).image?.alt)).toEqual(["", ""]);
  });
  expect(document.querySelectorAll(".slide")).toHaveLength(3);
  for (const id of [4, 6])
    expect(slide(id).element).toHaveAttribute("aria-hidden", "true");
  expect(screen.getAllByRole("img")).toEqual([slide(5).image]);

  // The same element is the open photo then, so there is nothing to load or to wait for.
  const { image } = slide(6);
  show({ id: 6, previous: 5, next: null });
  expect(screen.getByRole("img")).toBe(image);
  expect(slide(6).image).toBe(image);
  expect(outlinesShown()).toHaveLength(2);
  expect(document.querySelectorAll(".slide")).toHaveLength(2);
});

test("a photo without another beside it resists and goes back", async () => {
  const { moving, down, move, up } = await openOnPhone({ next: null });
  down(1, [250, 200]);
  move(1, [240, 200]);
  move(1, [40, 200], 10);
  const [, moved] = /\((.+)px\)/.exec(moving.style.transform) ?? [];
  expect(Number(moved)).toBeLessThan(-20);
  expect(Number(moved)).toBeGreaterThan(-100);
  up(1, [40, 200], 20);
  expect(moving.style.transform).toBe("");
  expect(onMove).not.toHaveBeenCalled();
});

test("a swipe waits until it is known what comes next", async () => {
  const { down, move, up, show } = await openOnPhone({ next: undefined });
  down(1, [250, 200]);
  move(1, [240, 200]);
  up(1, [140, 200], 50);
  expect(onMove).not.toHaveBeenCalled();
  show({ next: 6 });
  expect(onMove).toHaveBeenCalledExactlyOnceWith(6);
});

test("the photo before is known, also when the page does not say it yet", async () => {
  const { down, move, up, show } = await openOnPhone();
  down(1, [250, 200]);
  move(1, [240, 200]);
  up(1, [140, 200], 50);
  show({ id: 6, previous: undefined, next: undefined });
  expect(slide(5).element?.style.getPropertyValue("--side")).toBe("-1");
  press("ArrowLeft");
  expect(onMove).toHaveBeenLastCalledWith(5);
});

test("the photos glide, and a quick finger does not have to wait for that", async () => {
  const { phone, strip, moving, down, move, up, show } = await openOnPhone();
  phone.isCalm = false;
  const glides: {
    way: (string | undefined)[];
    cancel: () => void;
    onfinish: (() => void) | null;
  }[] = [];
  const animate = (frames: { transform: string }[]) => {
    const glide = {
      way: frames.map(({ transform }) => /-?[\d.]+/.exec(transform)?.[0]),
      ...{ cancel: vi.fn(), onfinish: null, ready: Promise.resolve() },
    };
    glides.push(glide);
    return glide;
  };
  Object.assign(moving, { animate });

  down(1, [250, 200]);
  move(1, [240, 200]);
  move(1, [140, 200], 20);
  up(1, [140, 200], 30);
  // To the next photo, and 16 more for the space between them.
  expect(glides.at(-1)?.way).toEqual(["-100", "-316"]);
  await vi.waitFor(() => {
    expect(onMove).toHaveBeenLastCalledWith(6);
  });
  show({ id: 6, previous: 5, next: 7 });
  // All photos have new places, and the strip makes up for it. So nothing jumps.
  expect(moving.style.getPropertyValue("--at")).toBe("1");
  expect(glides).toHaveLength(1);
  expect(glides[0]?.cancel).not.toHaveBeenCalled();

  // Halfway, another finger stops it and goes on.
  strip.left = -200;
  down(2, [250, 200], 100);
  expect(glides[0]?.cancel).toHaveBeenCalledOnce();
  expect(moving.style.getPropertyValue("--at")).toBe("");
  expect(moving.style.transform).toBe("translateX(116px)");
  move(2, [240, 200], 110);
  move(2, [200, 200], 130);
  expect(moving.style.transform).toBe("translateX(76px)");
  up(2, [200, 200], 135);
  expect(glides.at(-1)?.way).toEqual(["76", "-316"]);
  await vi.waitFor(() => {
    expect(onMove).toHaveBeenLastCalledWith(7);
  });

  // This time, the glide ends before the page shows the photo.
  glides.at(-1)?.onfinish?.();
  expect(moving.style.transform).toBe("translateX(-316px)");
  show({ id: 7, previous: 6, next: null });
  expect(moving.style.transform).toBe("");
  expect(glides).toHaveLength(2);
});

test("a swipe before the page shows the last one is not lost", async () => {
  const { down, move, up, show } = await openOnPhone();
  const flick = (finger: number) => {
    down(finger, [250, 200]);
    move(finger, [240, 200]);
    up(finger, [140, 200], 50);
  };
  for (const finger of [1, 2, 3]) flick(finger);
  expect(onMove).toHaveBeenCalledExactlyOnceWith(6);
  show({ id: 6, previous: 5, next: 7 });
  expect(onMove).toHaveBeenLastCalledWith(7);
  show({ id: 7, previous: 6, next: undefined });
  expect(onMove).toHaveBeenCalledTimes(2);
  show({ id: 7, previous: 6, next: 8 });
  expect(onMove).toHaveBeenLastCalledWith(8);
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

test("a page can add buttons and keys", async () => {
  const onPress = vi.fn();
  const button = { label: "Extra", pressed: true, letter: "F", onPress };
  const extra = { buttons: [button], busy: false, keysHint: "F is extra" };
  const { rerender } = open({ extra });
  await picture();
  screen.getByText("F is extra");
  const shown = screen.getByRole("button", { name: "Extra" });
  expect(shown).toHaveAttribute("aria-pressed", "true");
  expect(shown).toHaveAttribute("aria-keyshortcuts", "F");
  press("f");
  fireEvent.click(shown);
  expect(onPress).toHaveBeenCalledTimes(2);
  press("f", { repeat: true }); // holding it
  press("f", { ctrlKey: true }); // searches in the page
  press("g");
  expect(onPress).toHaveBeenCalledTimes(2);

  rerender(viewer({ extra: { ...extra, busy: true, problem: "No <b>" } }));
  fireEvent.click(shown);
  expect(onPress).toHaveBeenCalledTimes(2);
  expect(screen.getByRole("alert")).toHaveTextContent("No <b>");
});

test("without them, the letters do nothing", async () => {
  open();
  await picture();
  press("f");
  press("k");
  expect(screen.queryByRole("alert")).toBeNull();
  expect(
    screen.queryByRole("button", { name: text.lookalikes.favourite }),
  ).toBeNull();
  expect(onMove).not.toHaveBeenCalled();
  expect(onClose).not.toHaveBeenCalled();
});
