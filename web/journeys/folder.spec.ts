import { copyFile, rm } from "node:fs/promises";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { text } from "../src/text/en";
import { logIn } from "./owner";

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

  await copyFile(join(folder, "one.heic"), join(folder, "two.heic"));
  await page.getByRole("button", { name: text.checkFolder }).click();
  await expectScanned(page, 2);

  await page.getByText(text.skippedFiles(1)).click();
  await expect(page.getByText("notes.txt")).toBeVisible();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

  await rm(join(folder, "two.heic"));
  await page.getByRole("button", { name: text.checkFolder }).click();
  await expectScanned(page, 1);
});
