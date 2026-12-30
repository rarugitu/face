import { expect, type Page, test } from "@playwright/test";
import { text } from "../src/text/en";
import {
  addPictures,
  countPhotos,
  draw,
  expectAccessible,
  removeEverything,
} from "./faces";
import { logIn } from "./owner";

const title = (page: Page) => page.getByRole("heading", { level: 1 });
const headline = (page: Page) =>
  page.getByRole("status").getByRole("heading", { level: 2 });
const viewer = (page: Page) => page.locator("dialog.viewer");
const inGrid = (page: Page) => page.locator(".photo-grid a");
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

async function choose(page: Page, name: string, buffer: Buffer) {
  await page
    .getByLabel(text.chooseExample, { exact: true })
    .setInputFiles({ name, mimeType: "image/jpeg", buffer });
}

async function countUploads(page: Page) {
  const answer = await page.request.get("/api/uploads");
  return ((await answer.json()) as { count: number }).count;
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(120_000); // the first scan has to open the face models
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
  // From the photo folder. It has to be there first, so that the new ones come before it.
  await expect(inGrid(page)).toHaveCount(1, { timeout: 60_000 });
  // Two people, who are both in two photos.
  await addPictures(
    page,
    [{ looks: ["tall", "wide"] }, { looks: ["tall", "wide"], mirrored: true }],
    [2, 2],
  );
});
test.afterEach(async ({ page }) => {
  await removeEverything(page);
});

test("from a face in the viewer to photos with similar faces", async ({
  page,
}) => {
  await page.reload();
  await inGrid(page).first().click();
  await expect(viewer(page)).toBeVisible();
  const links = viewer(page).getByRole("link", { name: text.findSimilar });
  await expect(links).toHaveCount(2);
  await links.first().focus();
  await page.keyboard.press("Enter");

  await expect(viewer(page)).toBeHidden();
  await expect(title(page)).toHaveText(text.similarFaces);
  await expect(title(page)).toBeFocused();
  await expect(page).toHaveTitle(text.pageTitle(text.similarFaces));
  await expect(page).toHaveURL(/\/search\/face\/\d+$/);
  // The other photo of the same person, and not the one that the search began with.
  await expect(headline(page)).toHaveText(text.similarFound(1));
  await expect(page.getByText(text.onlySimilar)).toBeVisible();
  await expect(page.getByAltText(text.exampleFace)).toBeVisible();
  await expectAccessible(page);

  await page.reload();
  await expect(headline(page)).toHaveText(text.similarFound(1));
  await inGrid(page).focus();
  await page.keyboard.press("Enter");
  await expect(viewer(page).getByText("picture-1.jpg")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(viewer(page)).toBeHidden();
  await expect(inGrid(page)).toBeFocused();
});

test("a photo from outside is nowhere in the library afterwards", async ({
  page,
}) => {
  const [photos, uploads] = [await countPhotos(page), await countUploads(page)];
  await page.getByRole("link", { name: text.search, exact: true }).click();
  await page.getByRole("link", { name: text.searchWithPhoto }).click();
  await expect(title(page)).toHaveText(text.searchWithPhoto);
  await expectAccessible(page);

  await choose(page, "notes.jpg", Buffer.from("not a photo"));
  await expect(page.getByRole("alert")).toHaveText(text.exampleProblems[415]);
  await expectAccessible(page);

  // Someone we know, next to someone we do not.
  const outside = await draw(page, {
    looks: ["tall", "negative"],
    bright: true,
  });
  await choose(page, "cousin.jpg", outside);
  await expect(page.getByText(text.facesInExample(2))).toBeVisible({
    timeout: 30_000,
  });
  await expect(page.getByAltText(text.examplePhoto)).toBeVisible();
  await expectAccessible(page);
  await button(page, text.faceNumber(2)).click();
  await expect(headline(page)).toHaveText(text.similarFound(0));
  await button(page, text.faceNumber(1)).focus();
  await page.keyboard.press("Enter");
  await expect(headline(page)).toHaveText(text.similarFound(2));
  await expectAccessible(page);

  // Looking at a result does not lose the search.
  await inGrid(page).first().click();
  await expect(viewer(page)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(viewer(page)).toBeHidden();
  await expect(headline(page)).toHaveText(text.similarFound(2));
  await expect(page).toHaveURL(/\/search\/example$/);

  const kept = await page.evaluate(() =>
    JSON.stringify([
      window.history.state,
      Object.entries(localStorage),
      Object.entries(sessionStorage),
    ]),
  );
  expect(kept).not.toContain("cousin");
  await page.reload();
  await expect(title(page)).toHaveText(text.searchWithPhoto);
  await expect(page.getByAltText(text.examplePhoto)).toBeHidden();
  expect(await countPhotos(page)).toBe(photos);
  expect(await countUploads(page)).toBe(uploads);
  await page.goto("/");
  await expect(page.getByText("picture-1.jpg")).toBeVisible();
  await expect(page.getByText("cousin.jpg")).toBeHidden();
});

test("a photo from outside can be added to the library", async ({ page }) => {
  const photos = await countPhotos(page);
  await page.goto("/search/example");
  await choose(
    page,
    "cousin.jpg",
    await draw(page, { looks: ["tall"], bright: true }),
  );
  await expect(headline(page)).toHaveText(text.similarFound(2), {
    timeout: 30_000,
  });
  await button(page, text.addExample).click();
  await expect(page.getByText(text.exampleStates.added)).toBeVisible();
  await expectAccessible(page);
  await expect
    .poll(() => countPhotos(page), { timeout: 60_000 })
    .toBe(photos + 1);
});
