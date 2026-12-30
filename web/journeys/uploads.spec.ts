import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";
import { text } from "../src/text/en";
import { logIn } from "./owner";

const photo = new URL(
  "../../server/tests/fixtures/rotated.heic",
  import.meta.url,
);

test("uploading a photo and deleting it", async ({ page }) => {
  await logIn(page);
  await page.getByLabel(text.addPhotos).setInputFiles([
    {
      name: "rotated.heic",
      mimeType: "image/heic",
      buffer: await readFile(photo),
    },
    {
      name: "notes.jpg",
      mimeType: "image/jpeg",
      buffer: Buffer.from("not a photo"),
    },
  ]);
  await expect(page.getByText(text.uploaded(1, 0))).toBeVisible();
  await expect(page.getByRole("alert")).toContainText("notes.jpg");
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

  await page.reload();
  await page
    .getByRole("button", { name: text.deletePhoto("rotated.heic") })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: text.delete })
    .click();
  await expect(page.getByText(text.deleted("rotated.heic"))).toBeVisible();
  await expect(page.getByText(text.uploadedPhotos(1))).toBeHidden();
});
