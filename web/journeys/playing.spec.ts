import { readFile } from "node:fs/promises";
import { expect, type Page } from "@playwright/test";
import { en as text } from "../src/text/en";
import { expectAccessible, removeEverything } from "./faces";
import { problemsOnPhones } from "./layout";
import {
  addMovie,
  disconnectFolder,
  MOVIE,
  playSomethingElse,
  removeMovie,
} from "./movie";
import { test } from "./offline";
import { logIn } from "./owner";

const NAME = "Example Person";
const FIRST = "0:02 – 0:04";
const SECOND = "0:10 – 0:11";

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const player = (page: Page) => page.locator("dialog.viewer video");
const still = (page: Page, time: string) =>
  page.getByRole("img", { name: text.stillOf(NAME, time) });
const outline = (page: Page) =>
  page.locator(".slide:not([aria-hidden]) .outline");
const now = (page: Page) =>
  player(page).evaluate((video: HTMLVideoElement) => video.currentTime);
const press = (page: Page, name: string) => button(page, name).press("Enter");

async function expectGood(page: Page) {
  expect(await problemsOnPhones(page)).toEqual([]);
  await expectAccessible(page);
}

test.afterEach(async ({ page }) => {
  await removeMovie(page);
  await removeEverything(page);
});

test("M9 to M12: watching a movie with the keyboard", async ({
  page,
  browserName,
}) => {
  test.setTimeout(240_000); // the scan is part of it
  const isChromium = browserName === "chromium";
  await logIn(page);
  await expect(page.getByLabel(text.addPhotos)).toBeAttached();
  const { person, movie } = await addMovie(page, NAME);
  const address = `/search/photos/${String(movie)}?with=${String(person)}`;

  await test.step("a search for someone leads to their first moment", async () => {
    await page.goto(`/search?with=${String(person)}`);
    await page.locator(".photo-grid a").focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/[?&]at=2000/);
    await expect(still(page, "0:02").or(still(page, "0:03"))).toBeVisible();
    await expect(outline(page)).toHaveText(NAME);
    await expect(page.getByText(text.inYourSearch)).toBeVisible();
    await expect(player(page)).toHaveCount(0);
    await expectGood(page);
  });

  await test.step("the picture of another moment, and what can be corrected there", async () => {
    await press(page, text.pictureOfMoment(NAME, SECOND));
    await expect(page).toHaveURL(/[?&]at=10000/);
    await expect(outline(page)).toHaveText(NAME);
    await page.getByRole("link", { name: text.findSimilar }).click();
    await expect(page).toHaveURL(/\/search\/face\/\d+$/);
    await page.goBack();
    // Still the same moment.
    await expect(
      button(page, text.pictureOfMoment(NAME, SECOND)),
    ).toHaveAttribute("aria-pressed", "true");
    await expect(outline(page)).toHaveText(NAME);
  });

  // Chromium knows the sound of this movie but not its pictures, as on many computers.
  if (isChromium)
    await test.step("the browser cannot play it", async () => {
      await page.goto(address);
      await press(page, text.play);
      await expect(page.getByText(text.cannotBePlayed)).toBeVisible();
      await expect(player(page)).toHaveCount(0);
      await expect(outline(page)).toHaveText(NAME);
      await expect(button(page, text.playFrom("0:02"))).toBeFocused();
      await expect(button(page, text.playMoment(NAME, FIRST))).toHaveCount(0);
      await expectGood(page);
      const waiting = page.waitForEvent("download");
      await page.getByRole("link", { name: text.download }).press("Enter");
      const download = await waiting;
      expect(download.suggestedFilename()).toBe("party.mov");
      expect(await readFile(await download.path())).toEqual(
        await readFile(MOVIE),
      );
      await playSomethingElse(page);
    });

  await test.step("jumping to a moment while it plays", async () => {
    await page.goto(address);
    await press(page, text.playMoment(NAME, SECOND));
    await expect.poll(() => now(page)).toBeGreaterThanOrEqual(10);
    expect(
      await player(page).evaluate(
        (video: HTMLVideoElement) => video.videoWidth,
      ),
    ).toBe(320);
    await expect(outline(page)).toHaveCount(0);
    await press(page, text.playMoment(NAME, FIRST));
    await expect.poll(() => now(page)).toBeLessThan(9);
    await expect.poll(() => now(page)).toBeGreaterThan(2.1);
    await expectGood(page);
  });

  await test.step("the arrow keys belong to the player while it has the focus", async () => {
    await player(page).focus();
    await page.keyboard.press("ArrowRight");
    await page.keyboard.press("ArrowLeft");
    await expect(page).toHaveURL(new RegExp(`/photos/${String(movie)}\\?`));
    await expect(player(page)).toHaveCount(1);
  });

  await test.step("it stops when someone goes on to a photo, and stays so", async () => {
    await page.goto(`/photos/${String(movie)}`);
    await press(page, text.play);
    await expect.poll(() => now(page)).toBeGreaterThan(0);
    const next = button(page, text.nextPhoto);
    await expect(next).toHaveAttribute("aria-disabled", "false");
    await next.focus();
    await page.keyboard.press("ArrowRight");
    await expect(page).not.toHaveURL(new RegExp(`/photos/${String(movie)}$`));
    await expect(player(page)).toHaveCount(0);
    await page.keyboard.press("ArrowLeft");
    await expect(button(page, text.play)).toBeVisible();
    await expect(player(page)).toHaveCount(0);
  });

  await test.step("the folder is off, and comes back", async () => {
    await page.unroute("**/api/photos/*/movie");
    const connect = await disconnectFolder();
    try {
      await page.goto(`${address}&at=10000`);
      await expect(page.getByText(text.movieProblems.folder_off)).toBeVisible();
      await expect(outline(page)).toHaveText(NAME);
      await expectGood(page);
      await press(page, text.playFrom("0:10"));
      await expect(page.getByText(text.movieProblems.folder_off)).toBeVisible();
      await expect(player(page)).toHaveCount(0);
    } finally {
      await connect();
    }
    if (isChromium) await playSomethingElse(page);
    await press(page, text.playFrom("0:10"));
    await expect.poll(() => now(page)).toBeGreaterThanOrEqual(10);
  });
});
