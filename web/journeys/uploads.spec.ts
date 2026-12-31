import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { expect } from "@playwright/test";
import { en as text } from "../src/text/en";
import { test } from "./offline";
import { logIn } from "./owner";

// It holds one face. The photo in the folder of the other journey holds none.
const photo = new URL(
  "../../server/tests/fixtures/astronaut.jpg",
  import.meta.url,
);

test("uploading a photo, seeing it scanned, and deleting it", async ({
  page,
}) => {
  test.setTimeout(90_000); // the first scan has to open the face models
  await logIn(page);
  await page.getByLabel(text.addPhotos).setInputFiles([
    {
      name: "astronaut.jpg",
      mimeType: "image/jpeg",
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

  // Without reloading, because the page follows the scan by itself.
  const upload = page
    .getByRole("listitem")
    .filter({ hasText: "astronaut.jpg" });
  await expect(upload).toContainText(text.scanStates.done, { timeout: 60_000 });
  await expect(page.getByText(text.scanFinished)).toBeVisible({
    timeout: 30_000,
  });
  // How many photos there are depends on the folder, but only this one has a face.
  await expect(page.getByText(/Faces found: 1\./)).toBeVisible();
  const preview = page.getByRole("img").first();
  await expect(preview).toBeVisible();
  await expect
    .poll(() =>
      preview.evaluate((image) => (image as HTMLImageElement).naturalWidth),
    )
    .toBeGreaterThan(0);
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);

  await page.reload();
  await page
    .getByRole("button", { name: text.deletePhoto("astronaut.jpg") })
    .click();
  await page
    .getByRole("dialog")
    .getByRole("button", { name: text.delete })
    .click();
  await expect(page.getByText(text.deleted("astronaut.jpg"))).toBeVisible();
  await expect(page.getByText(text.uploadedPhotos(1))).toBeHidden();
  await expect(page.getByText(/Faces found: 0\./)).toBeVisible();
});
