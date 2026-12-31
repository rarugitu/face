import { rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";
import { en as text } from "../src/text/en";
import { test } from "./offline";
import { logIn } from "./owner";
import { makePhoto } from "./photo";

const folder = process.env.FACE_PHOTO_FOLDER ?? "";

/** The page follows the scan by itself. Exact, because the text while waiting starts the same. */
async function expectScanned(page: Page, files: number) {
  await expect(
    page.getByText(text.folderFiles(files, 0), { exact: true }),
  ).toBeVisible({ timeout: 30_000 });
}

test("noticing a new photo and a removed one", async ({ page }) => {
  test.setTimeout(90_000); // the first scan has to open the face models
  await logIn(page);
  await page.getByRole("link", { name: text.folder }).click();
  await expectScanned(page, 1);

  const taken = {
    date: "2023:07:01 12:30:00",
    latitude: 50.0614,
    longitude: 19.9366,
  };
  await writeFile(join(folder, "krakow.jpg"), await makePhoto(taken));
  await page.getByRole("button", { name: text.checkFolder }).click();
  await expectScanned(page, 2);

  await page.getByText(text.skippedFiles(1)).click();
  await expect(page.getByText("notes.txt")).toBeVisible();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

  await page.goto("/search?country=PL");
  await expect(
    page.getByRole("status").getByRole("heading", { level: 2 }),
  ).toHaveText(text.photosFound(1));
  await page.goBack();

  await rm(join(folder, "krakow.jpg"));
  await page.getByRole("button", { name: text.checkFolder }).click();
  await expectScanned(page, 1);
  // It stays in the library until the owner removes it. The other journeys expect it to be gone.
  await page
    .getByRole("button", { name: text.removePhoto("krakow.jpg") })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: text.remove, exact: true })
    .click();
  await expect(page.getByText(text.gonePhotos(1))).toBeHidden();
});
