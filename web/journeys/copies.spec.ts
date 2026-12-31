import { readFile } from "node:fs/promises";
import { expect, type Page } from "@playwright/test";
import { en as text } from "../src/text/en";
import { countPhotos, expectAccessible, removeEverything } from "./faces";
import { test } from "./offline";
import { logIn } from "./owner";

const astronaut = new URL(
  "../../server/tests/fixtures/astronaut.jpg",
  import.meta.url,
);

/** The same picture in another size and format. */
async function draw(page: Page, side: number, type: string): Promise<Buffer> {
  const source = (await readFile(astronaut)).toString("base64");
  const address = await page.evaluate(
    async ({ source, side, type }) => {
      const image = new Image();
      image.src = `data:image/jpeg;base64,${source}`;
      await image.decode();
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = side;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("no canvas");
      context.imageSmoothingQuality = "high";
      context.drawImage(image, 0, 0, side, side);
      return canvas.toDataURL(type, 0.92);
    },
    { source, side, type },
  );
  return Buffer.from(address.slice(address.indexOf(",") + 1), "base64");
}

test("a picture in two sizes is shown once", async ({ page }) => {
  test.setTimeout(100_000); // the first scan has to open the face models
  await logIn(page);
  // The one from the photo folder, which is always there.
  await expect(page.locator(".photo-grid a")).toHaveCount(1, {
    timeout: 60_000,
  });
  const before = await countPhotos(page);
  const marks = page.locator(".photo-grid .copies-mark");
  const viewer = page.locator("dialog.viewer");
  try {
    await page.getByLabel(text.addPhotos).setInputFiles([
      {
        ...{ name: "large.png", mimeType: "image/png" },
        buffer: await draw(page, 1400, "image/png"),
      },
      {
        ...{ name: "small.jpg", mimeType: "image/jpeg" },
        buffer: await draw(page, 1000, "image/jpeg"),
      },
    ]);
    for (const name of ["large.png", "small.jpg"])
      await expect(
        page.getByRole("listitem").filter({ hasText: name }),
      ).toContainText(text.scanStates.done, { timeout: 60_000 });
    await expect(marks).toHaveCount(1, { timeout: 30_000 });
    await expect(marks).toContainText(text.moreCopies(1));
    expect(await countPhotos(page)).toBe(before + 1);
    await expectAccessible(page);

    await marks.click(); // it is part of the link
    await expect(viewer.getByText("large.png")).toBeVisible();
    await expect(viewer.getByText(text.shownOnce(1))).toBeVisible();
    await expect(viewer.getByText("small.jpg")).toBeVisible();
    await expectAccessible(page);

    // Looking at the copy, and back.
    const what = `${text.pixels(1000, 1000)}, JPEG`;
    await viewer.getByRole("button", { name: text.openCopy(what) }).click();
    await expect(viewer.getByText(text.hiddenCopy)).toBeVisible();
    await viewer.locator(".copies .open").click();
    await expect(viewer.getByText(text.shownOnce(1))).toBeVisible();

    await viewer.getByRole("button", { name: text.notTheSameAs(what) }).click();
    await expect(viewer.getByText(text.shownBoth)).toBeVisible();
    await expect.poll(() => countPhotos(page)).toBe(before + 2);
    await expectAccessible(page);
    await viewer.getByRole("button", { name: /^Undo: You said/ }).click();
    await expect(viewer.getByText(text.shownOnce(1))).toBeVisible();
    await expect.poll(() => countPhotos(page)).toBe(before + 1);
    await page.keyboard.press("Escape");

    // Without the large one, the small one is there.
    await page
      .getByRole("button", { name: text.deletePhoto("large.png") })
      .click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: text.delete })
      .click();
    await expect(page.getByText(text.deleted("large.png"))).toBeVisible();
    await expect(marks).toHaveCount(0);
    expect(await countPhotos(page)).toBe(before + 1);
  } finally {
    await removeEverything(page);
  }
});
