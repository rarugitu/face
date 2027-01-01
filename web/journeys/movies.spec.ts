import { execFileSync } from "node:child_process";
import { expect, type Page } from "@playwright/test";
import { en as text } from "../src/text/en";
import { addPictures, expectAccessible, removeEverything } from "./faces";
import { problemsOnPhones } from "./layout";
import { test } from "./offline";
import { logIn } from "./owner";

const NAME = "Example Person";
const LENGTH = 3_930_000; // 1:05:30
const movieName =
  "Movie without a date, 1 hour, 5 minutes, and 30 seconds long";

const headline = (page: Page) =>
  page.getByRole("status").getByRole("heading", { level: 2 });
const movie = (page: Page) => page.getByRole("link", { name: movieName });
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const radio = (page: Page, name: string) => page.getByRole("radio", { name });

/** Makes the newest photo a movie, with its face from 0:12 on. */
function makeMovie() {
  const sql = `
    WITH movie AS (
      UPDATE photos SET kind = 'movie', length_ms = ${String(LENGTH)}, preview_at_ms = 12400
      WHERE id = (SELECT max(id) FROM photos) RETURNING id
    )
    UPDATE faces SET seen_from_ms = 12400, seen_at_ms = 13000, seen_to_ms = 40000
    WHERE photo_id = (SELECT id FROM movie)`;
  const project = process.env.COMPOSE_PROJECT_NAME ?? "face-smoke-test";
  execFileSync(
    "docker",
    [
      ...["exec", `${project}-database-1`, "psql", "--username", "face"],
      ...["--set", "ON_ERROR_STOP=1", "--command", sql],
    ],
    { stdio: "pipe" },
  );
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(120_000); // each journey waits for a scan
  await logIn(page);
  await addPictures(
    page,
    [{ looks: ["plain"] }, { looks: ["plain"], mirrored: true }],
    [2],
  );
  const answer = await page.request.get("/api/people?show=unnamed");
  const { people } = (await answer.json()) as { people: { id: number }[] };
  const id = String(people[0]?.id);
  await page.request.put(`/api/people/${id}/name`, { data: { name: NAME } });
  makeMovie();
});

test.afterEach(async ({ page }) => {
  await removeEverything(page);
});

test("M7: a movie shows its length in every list, and a face leads to its moment", async ({
  page,
  isMobile,
}) => {
  await page.goto("/");
  await expect(movie(page)).toHaveCount(1);
  await expect(movie(page).getByText("1:05:30")).toBeVisible();
  await expectAccessible(page);
  if (isMobile) expect(await problemsOnPhones(page)).toEqual([]);

  await page.goto("/people");
  await page.getByRole("link", { name: NAME }).first().click();
  await expect(page.getByText("1 photo and 1 movie")).toBeVisible();
  await expectAccessible(page);
  const moment = page.getByRole("link", { name: /^Movie, from 0:12/ });
  await expect(moment).toHaveAttribute(
    "href",
    /^\/photos\/\d+\?at=12400&face=\d+$/,
  );
  await moment.click();
  await expect(page).toHaveURL(/\/photos\/\d+\?at=12400&face=\d+$/);
  await expect(
    page.getByRole("heading", { name: "Movie without a date" }),
  ).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page).toHaveURL(/\/people\/\d+$/);
});

test("M8: a search for only movies, with the keyboard", async ({
  page,
  isMobile,
}) => {
  await page.goto("/search");
  await expect(headline(page)).toHaveText(/ photos? and 1 movie$/);
  await radio(page, "Photos and movies").focus();
  await page.keyboard.press("ArrowDown");
  await expect(radio(page, "Only photos")).toBeChecked();
  await page.keyboard.press("ArrowDown");
  await expect(radio(page, "Only movies")).toBeChecked();
  await button(page, text.searchButton).focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/search\?kind=movie$/);
  await expect(headline(page)).toHaveText("1 movie");
  await expect(movie(page)).toBeVisible();
  await expectAccessible(page);
  if (isMobile) expect(await problemsOnPhones(page)).toEqual([]);

  // Opened again from its address, together with a condition that no movie meets.
  await page.goto("/search?kind=movie&country=PL");
  // On phones, the form makes room for the results.
  if (isMobile) await button(page, text.changeSearch).tap();
  await expect(radio(page, "Only movies")).toBeChecked();
  await expect(headline(page)).toHaveText("No movies fit this search.");
  await page
    .getByRole("link", { name: "Remove “in Poland”: 1 movie", exact: true })
    .click();
  await expect(page).toHaveURL(/\/search\?kind=movie$/);
});
