import { copyFile, readdir, readFile, rename, rm } from "node:fs/promises";
import { join } from "node:path";
import { expect, type Page } from "@playwright/test";

const folder = process.env.FACE_PHOTO_FOLDER ?? "";
const fixture = (name: string) =>
  new URL(`../../server/tests/fixtures/${name}`, import.meta.url).pathname;

/** In HEVC, like the movies of iPhones. */
export const MOVIE = fixture("movie-face.mov");
const PLAYABLE = fixture("movie-face.webm");
const NAME = "party.mov";

async function checkFolder(page: Page) {
  const answer = await page.request.post("/api/folder/check");
  expect(answer.ok()).toBe(true);
}

/**
 * Puts a movie into the connected folder, and waits until the scanner has found the same face in two
 * moments: 0:02 to 0:04, and 0:10 to 0:11. Names that person, and returns the numbers of both.
 */
export async function addMovie(page: Page, name: string) {
  await copyFile(MOVIE, join(folder, NAME));
  await checkFolder(page);
  let person = 0;
  await expect
    .poll(
      async () => {
        const answer = await page.request.get("/api/people?show=unnamed");
        const { people } = (await answer.json()) as {
          people: { id: number; faces: number; movies: number }[];
        };
        const found = people.find((one) => one.movies === 1 && one.faces === 2);
        person = found?.id ?? 0;
        return person;
      },
      { timeout: 90_000 },
    )
    .toBeGreaterThan(0);
  await page.request.put(`/api/people/${String(person)}/name`, {
    data: { name },
  });
  const answer = await page.request.get("/api/search?kind=movie");
  const { photos } = (await answer.json()) as { photos: { id: number }[] };
  return { person, movie: photos[0]?.id ?? 0 };
}

/** The other journeys expect a folder and a library without movies. */
export async function removeMovie(page: Page) {
  await rm(join(folder, NAME), { force: true });
  await checkFolder(page);
  let gone: number[] = [];
  await expect
    .poll(
      async () => {
        const answer = await page.request.get("/api/search?kind=movie");
        const { photos } = (await answer.json()) as {
          photos: { id: number }[];
        };
        const state = await page.request.get("/api/folder");
        gone = ((await state.json()) as { gone: { id: number }[] }).gone.map(
          ({ id }) => id,
        );
        return photos.every(({ id }) => gone.includes(id));
      },
      { timeout: 30_000 },
    )
    .toBe(true);
  await page.request.post("/api/folder/remove", { data: { ids: gone } });
}

/**
 * Not every Chromium has the codecs of phones, and none for tests knows HEVC. So it gets the same
 * movie in another format, which the server itself never sends.
 */
export async function playSomethingElse(page: Page) {
  const movie = await readFile(PLAYABLE);
  await page.route("**/api/photos/*/movie", async (route) => {
    // Without the part that it asked for, the browser cannot jump.
    const range = await route.request().headerValue("range");
    const [, start = "0", end = ""] =
      /^bytes=(\d+)-(\d*)$/.exec(range ?? "") ?? [];
    const part = movie.subarray(
      Number(start),
      end ? Number(end) + 1 : undefined,
    );
    const last = Number(start) + part.length - 1;
    await route.fulfill({
      status: 206,
      contentType: "video/webm",
      headers: {
        "Accept-Ranges": "bytes",
        "Content-Range": `bytes ${start}-${String(last)}/${String(movie.length)}`,
      },
      body: part,
    });
  });
}

/** Makes the folder look like one whose disk is off. What it returns connects it again. */
export async function disconnectFolder(): Promise<() => Promise<void>> {
  // A folder with nothing but hidden files counts as one.
  const files = await readdir(folder);
  const hidden = files.map((name) => [name, `.${name}`] as const);
  for (const [name, other] of hidden)
    await rename(join(folder, name), join(folder, other));
  return async () => {
    for (const [name, other] of hidden)
      await rename(join(folder, other), join(folder, name));
  };
}
