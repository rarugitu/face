import { copyFile, rm } from "node:fs/promises";
import { join } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { text } from "../src/text/en";
import { logIn } from "./owner";

const folder = process.env.FACE_PHOTO_FOLDER ?? "";

test("noticing a new photo and a removed one", async ({ page }) => {
  await logIn(page);
  await page.getByRole("link", { name: text.folder }).click();
  await expect(page.getByText(text.folderFiles(1, 1))).toBeVisible();

  await copyFile(join(folder, "one.heic"), join(folder, "two.heic"));
  await page.getByRole("button", { name: text.checkFolder }).click();
  await expect(page.getByText(text.folderFiles(2, 2))).toBeVisible();

  await page.getByText(text.skippedFiles(1)).click();
  await expect(page.getByText("notes.txt")).toBeVisible();
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

  await rm(join(folder, "two.heic"));
  await page.getByRole("button", { name: text.checkFolder }).click();
  await expect(page.getByText(text.folderFiles(1, 1))).toBeVisible();
});
