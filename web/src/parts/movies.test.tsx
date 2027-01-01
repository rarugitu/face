import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import type { FaceDetails, OriginalProblem, PhotoDetails } from "../api";
import { text } from "../text";
import { describeWithFaces } from "./describePhoto";
import { momentAt, peopleInMovie, timesOf } from "./moments";
import { PhotoViewer } from "./PhotoViewer";
import { useViewer } from "./useViewer";

const ANNA = { id: 7, name: "Anna" };
const TOM = { id: 8, name: "Tom" };
const GROUP = { id: 9, name: null };

/** A face from one second to another, and best seen one second after it came. */
const face = (
  id: number,
  person: FaceDetails["person"],
  from: number,
  to: number,
): FaceDetails => ({
  ...{ id, person, left: 0.25, top: 0.25, right: 0.5, bottom: 0.5 },
  seen_from_ms: from * 1000,
  seen_at_ms: Math.min(from + 1, to) * 1000,
  seen_to_ms: to * 1000,
});

const FACES = [
  face(1, null, 3, 5),
  face(2, TOM, 0, 20),
  face(3, ANNA, 65, 70),
  face(4, ANNA, 0, 12),
  face(5, GROUP, 30, 30),
  face(6, GROUP, 8, 9),
];

const movie: PhotoDetails = {
  ...{ id: 5, kind: "movie", length_ms: 80_000, width: 1920, height: 1080 },
  ...{ taken_at: "2023-07-01T12:30:05", spot: null, place: null },
  files: [{ name: "a.mov", folder: "", missing: false }],
  ...{ faces: FACES, shown: true, copies: [], different: [] },
};
const photo: PhotoDetails = {
  ...{ ...movie, id: 6, kind: "photo", length_ms: null, faces: [] },
};

let problem: OriginalProblem | null;
let stateFails: boolean;
let asked: string[];
beforeEach(() => {
  problem = null;
  stateFails = false;
  asked = [];
  vi.restoreAllMocks();
  vi.stubGlobal(
    "fetch",
    vi.fn((address: string) => {
      asked.push(address);
      if (address.endsWith("/state"))
        return stateFails
          ? Promise.reject(new Error("no connection"))
          : Promise.resolve(Response.json({ problem }));
      return Promise.resolve(
        Response.json(address.endsWith("/5") ? movie : photo),
      );
    }),
  );
});

const onLoggedOut = () => undefined; // always the same one, as in the app

/** A movie, and a photo after it, on a page that keeps them in the address. */
function Page(props: { wanted: number[] }) {
  const viewer = useViewer("/search", "/search/photos");
  const { pathname, search } = useLocation();
  return (
    <>
      <output>{pathname + search}</output>
      {viewer.id !== undefined && (
        <PhotoViewer
          id={viewer.id}
          moment={viewer.moment}
          wanted={props.wanted}
          previous={viewer.id === 6 ? 5 : null}
          next={viewer.id === 5 ? 6 : null}
          onMove={viewer.move}
          onClose={viewer.close}
          onLoggedOut={onLoggedOut}
          faceActions={({ id }) => <a href="/">Actions {id}</a>}
        />
      )}
    </>
  );
}

async function open(search = "", wanted: number[] = []) {
  render(
    <MemoryRouter initialEntries={[`/search/photos/5${search}`]}>
      <Routes>
        <Route path="/search/*" element={<Page wanted={wanted} />} />
      </Routes>
    </MemoryRouter>,
  );
  await screen.findByRole("heading", { name: text.inMovie });
}

const address = () => document.querySelector("output")?.textContent;
const button = (name: string) => screen.getByRole("button", { name });
const click = (name: string) => fireEvent.click(button(name));
const player = () => document.querySelector("video");
const playing = () => {
  const found = player();
  if (!found) throw new Error("Nothing plays");
  return found;
};
const still = () =>
  document.querySelector<HTMLImageElement>('img[src*="/stills/"]');
const outlines = () =>
  [...document.querySelectorAll(".slide:not([aria-hidden]) .outline")].map(
    (one) => one.textContent,
  );
const actions = () =>
  screen.queryAllByText(/^Actions/).map((one) => one.textContent);

function fail(element: HTMLVideoElement, code: number, at = 0) {
  Object.defineProperty(element, "error", { value: { code } });
  element.currentTime = at;
  act(() => {
    element.dispatchEvent(new Event("error"));
  });
}

// What is known about the moments

test("M9: people who were searched for come first, and those without a name last", () => {
  const names = (wanted: number[]) =>
    peopleInMovie(FACES, wanted).map(({ name, number, moments }) => [
      name ?? number,
      ...moments.map(({ id }) => id),
    ]);
  expect(names([])).toEqual([
    ["Tom", 2],
    ["Anna", 4, 3],
    [1, 1],
    [2, 6, 5],
  ]);
  expect(names([7])[0]).toEqual(["Anna", 4, 3]);
  expect(peopleInMovie([], [7])).toEqual([]);
});

test("M9: an address leads to the right one of several moments", () => {
  const people = peopleInMovie(FACES, []);
  const at = (ms: number | undefined, id?: number) =>
    momentAt(people, ms, id)?.id;
  expect(at(undefined)).toBeUndefined();
  expect(at(0, 4)).toBe(4);
  expect(at(0)).toBe(2);
  expect(at(65_000)).toBe(3);
  expect(at(66_000)).toBe(3);
  expect(at(66_000, 99)).toBe(3); // a face that is not there any more
  expect(at(79_000)).toBeUndefined();
  expect(momentAt(peopleInMovie(FACES, [7]), 0, undefined)?.id).toBe(4);
});

test("a short moment has only one time", () => {
  expect(timesOf(face(1, null, 12, 40))).toBe("0:12 – 0:40");
  expect(timesOf(face(1, null, 12, 12))).toBe("0:12");
});

test("everyone in a movie counts once", () => {
  expect(describeWithFaces(movie)).toBe(
    "Movie from July 1, 2023, 1 minute and 20 seconds long, with Tom, Anna, and 2 faces without a name",
  );
});

// Playing

test("M10: a movie opens with its preview, and loads and plays nothing by itself", async () => {
  await open();
  expect(player()).toBeNull();
  expect(still()).toBeNull();
  expect(outlines()).toEqual([]);
  expect(asked.filter((one) => one.endsWith("/movie"))).toEqual([]);
  screen.getByText("1:20");

  click(text.play);
  expect(playing()).toHaveAttribute("src", "/api/photos/5/movie");
  expect(playing()).toHaveAttribute("playsinline");
  expect(playing()).toHaveAttribute("controls");
  expect(playing()).toHaveFocus();
  expect(playing()).toHaveAccessibleName("Movie from July 1, 2023");
  // There is no larger version of it.
  expect(button(text.fullSize)).toHaveAttribute("aria-disabled", "true");
  click(text.fullSize);
  expect(document.querySelector('img[src$="/full"]')).toBeNull();
});

test("M9: choosing a moment jumps there, and nothing is drawn on a movie that plays", async () => {
  const play = vi.spyOn(HTMLMediaElement.prototype, "play");
  await open();
  click(text.playMoment("Anna", "1:05 – 1:10"));
  const element = playing();
  element.dispatchEvent(new Event("loadedmetadata"));
  expect(element.currentTime).toBe(65);
  expect(play).toHaveBeenCalledTimes(1);
  expect(still()).toBeNull();
  expect(outlines()).toEqual([]);
  expect(actions()).toEqual(["Actions 3"]);
  expect(address()).toBe("/search/photos/5?at=65000&face=3");

  // The next one, in the same player, which knows the movie by now.
  Object.defineProperty(element, "readyState", { value: 4 });
  click(text.playMoment("Tom", "0:00 – 0:20"));
  expect(playing()).toBe(element);
  expect(element.currentTime).toBe(0);
  expect(play).toHaveBeenCalledTimes(2);
  element.currentTime = 9;
  click(text.playMoment("Tom", "0:00 – 0:20"));
  expect(element.currentTime).toBe(0);
});

test("M9: a moment in the address opens the movie there", async () => {
  await open("?with=7&at=65000&face=3", [7]);
  expect(still()).toHaveAttribute("src", "/api/photos/5/stills/66000");
  const [first] = within(
    screen.getByRole("heading", { name: text.inMovie }).parentElement ??
      document.body,
  ).getAllByRole("heading", { level: 4 });
  expect(first).toHaveTextContent("Anna");
  expect(screen.getAllByText(text.inYourSearch)).toHaveLength(1);
  click(text.playFrom("1:05"));
  playing().dispatchEvent(new Event("loadedmetadata"));
  expect(playing().currentTime).toBe(65);
});

test("a time without a face is good for playing, too", async () => {
  await open("?at=75000");
  expect(still()).toBeNull();
  button(text.playFrom("1:15"));
});

// Still pictures

test("M11: the picture of a moment has the face outlined, and everything to correct it", async () => {
  await open("?with=7");
  expect(actions()).toEqual([]);
  const name = text.pictureOfMoment("Anna", "1:05 – 1:10");
  click(name);
  expect(button(name)).toHaveAttribute("aria-pressed", "true");
  expect(address()).toBe("/search/photos/5?with=7&at=65000&face=3");
  const image = screen.getByRole("img", { name: text.stillOf("Anna", "1:06") });
  // Not on the preview, before the right picture is there.
  expect(outlines()).toEqual([]);
  fireEvent.load(image);
  expect(outlines()).toEqual(["Anna"]);
  expect(actions()).toEqual(["Actions 3"]);
  click(text.outlineFaces);
  expect(outlines()).toEqual([]);

  // Once more shows the preview again.
  click(name);
  expect(still()).toBeNull();
  expect(address()).toBe("/search/photos/5?with=7");
});

test("M11: a face without a name has the same number in the list and on the picture", async () => {
  await open();
  click(text.pictureOfMoment(text.unnamedFace(2), "0:30"));
  const image = still();
  if (!image) throw new Error("There is no picture");
  fireEvent.load(image);
  expect(outlines()).toEqual(["2"]);
});

test("M11: a picture takes the place of the movie that plays", async () => {
  await open();
  click(text.playMoment("Tom", "0:00 – 0:20"));
  const name = text.pictureOfMoment("Tom", "0:00 – 0:20");
  expect(button(name)).toHaveAttribute("aria-pressed", "false");
  click(name);
  expect(player()).toBeNull();
  expect(still()).toHaveAttribute("src", "/api/photos/5/stills/1000");
});

// What can go wrong

test.each(["unknown kind", "only sound"])(
  "M10: says that the browser cannot play it, and shows pictures: %s",
  async (what) => {
    await open();
    click(text.play);
    if (what === "only sound")
      act(() => {
        playing().dispatchEvent(new Event("loadeddata")); // without a width
      });
    else fail(playing(), 4);
    await screen.findByText(text.cannotBePlayed);
    expect(player()).toBeNull();
    // There is something to see, and the keyboard is not lost.
    expect(still()).not.toBeNull();
    expect(document.activeElement).toHaveClass("play");
    // Moments lead to pictures now.
    expect(
      screen.queryByRole("button", {
        name: text.playMoment("Anna", "1:05 – 1:10"),
      }),
    ).toBeNull();
    click(text.pictureOfMoment("Anna", "1:05 – 1:10"));
    expect(still()).toHaveAttribute("src", "/api/photos/5/stills/66000");
    expect(screen.getByRole("link", { name: text.download })).toHaveAttribute(
      "aria-disabled",
      "false",
    );
  },
);

test("a movie with a picture goes on", async () => {
  await open();
  click(text.play);
  Object.defineProperty(playing(), "videoWidth", { value: 1920 });
  act(() => {
    playing().dispatchEvent(new Event("loadeddata"));
  });
  expect(player()).not.toBeNull();
});

test.each(["folder_off", "no_access", "changed", "gone"] as const)(
  "M12: says why a movie cannot be played: %s",
  async (reason) => {
    problem = reason;
    await open();
    await screen.findByText(text.movieProblems[reason]);
    click(text.pictureOfMoment("Tom", "0:00 – 0:20"));
    expect(still()).not.toBeNull();
    expect(screen.getByRole("link", { name: text.download })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    // Meanwhile, the disk may be there again.
    click(text.play);
    expect(player()).not.toBeNull();
    expect(screen.queryByText(text.movieProblems[reason])).toBeNull();
  },
);

test("M12: a folder that goes off while a movie plays", async () => {
  await open();
  click(text.play);
  problem = "folder_off";
  fail(playing(), 2);
  await screen.findByText(text.movieProblems.folder_off);
});

test("a movie that stops halfway can go on from there", async () => {
  await open("?at=65000&face=3");
  click(text.playFrom("1:05"));
  fail(playing(), 2, 68);
  await screen.findByText(text.movieStopped);
  click(text.playFrom("1:08"));
  playing().dispatchEvent(new Event("loadedmetadata"));
  expect(playing().currentTime).toBe(68);
});

test("a late answer about what was wrong does not disturb a movie that plays again", async () => {
  await open();
  click(text.play);
  let answer: (response: Response) => void = () => undefined;
  const promise = new Promise<Response>((resolve) => {
    answer = resolve;
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(() => promise),
  );
  fail(playing(), 2, 68);
  expect(fetch).toHaveBeenCalledOnce();
  click(text.playFrom("1:08"));
  answer(Response.json({ problem: null }));
  await act(async () => {
    await promise;
    await new Promise((resolve) => setTimeout(resolve, 20));
  });
  expect(player()).not.toBeNull();
  expect(screen.queryByText(text.movieStopped)).toBeNull();
});

test("no connection is not the fault of the browser", async () => {
  await open();
  click(text.play);
  stateFails = true;
  fail(playing(), 4);
  await screen.findByText(text.serverProblem);
});

test("M9: a movie without faces", async () => {
  vi.stubGlobal("fetch", () =>
    Promise.resolve(Response.json({ ...movie, faces: [], problem: null })),
  );
  await open();
  screen.getByText(text.noFacesInMovie);
  expect(screen.queryByText(text.noFaces)).toBeNull();
});

// Going on to other photos

test("a movie stops when it is left, and does not go on when someone comes back", async () => {
  const pause = vi.spyOn(HTMLMediaElement.prototype, "pause");
  await open("?with=7&at=65000&face=3");
  click(text.playFrom("1:05"));
  const element = playing();
  click(text.nextPhoto);
  await screen.findByText(text.noFaces);
  expect(pause).toHaveBeenCalledOnce();
  expect(element).not.toHaveAttribute("src");
  expect(address()).toBe("/search/photos/6?with=7");
  expect(player()).toBeNull();

  click(text.previousPhoto);
  await screen.findByRole("heading", { name: text.inMovie });
  expect(player()).toBeNull();
  expect(still()).toBeNull();
});

test("the keys of the player do not change photos, and others still do", async () => {
  await open();
  click(text.play);
  fireEvent.keyDown(playing(), { key: "ArrowRight" });
  expect(address()).toBe("/search/photos/5");
  fireEvent.keyDown(button(text.close), { key: "ArrowRight" });
  expect(address()).toBe("/search/photos/6");
});

test("Escape closes a movie that plays", async () => {
  await open();
  click(text.play);
  fireEvent.keyDown(playing(), { key: "Escape" });
  expect(address()).toBe("/search");
});

test("a movie beside the open photo is only a preview", async () => {
  await open("");
  click(text.nextPhoto);
  await screen.findByText(text.noFaces);
  const beside = document.querySelector(".slide[aria-hidden]");
  expect(
    beside?.querySelector('img[src="/api/photos/5/preview"]'),
  ).toBeTruthy();
  expect(beside?.querySelector("video, button")).toBeNull();
  expect(beside?.querySelector(".play")).toBeTruthy();
});
