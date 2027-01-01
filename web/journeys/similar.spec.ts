import { readFile } from "node:fs/promises";
import { expect, type Page } from "@playwright/test";
import type { LookalikePage } from "../src/api";
import { en as text } from "../src/text/en";
import { expectAccessible, removeEverything } from "./faces";
import { problemsOnPhones } from "./layout";
import { test } from "./offline";
import { logIn } from "./owner";

const astronaut = new URL(
  "../../server/tests/fixtures/astronaut.jpg",
  import.meta.url,
);
const words = text.lookalikes;

/** The same scene, moved a little as in the next shot of a burst, or in another size. */
async function draw(page: Page, side: number, moved: number): Promise<Buffer> {
  const source = (await readFile(astronaut)).toString("base64");
  const address = await page.evaluate(
    async ({ source, side, moved }) => {
      const image = new Image();
      image.src = `data:image/jpeg;base64,${source}`;
      await image.decode();
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = side;
      const context = canvas.getContext("2d");
      if (!context) throw new Error("no canvas");
      context.imageSmoothingQuality = "high";
      // Larger than the picture, so that no edge comes into view.
      context.drawImage(image, moved - 20, moved - 20, side + 40, side + 40);
      return canvas.toDataURL("image/jpeg", 0.92);
    },
    { source, side, moved },
  );
  return Buffer.from(address.slice(address.indexOf(",") + 1), "base64");
}

const title = (page: Page) => page.getByRole("heading", { level: 1 });
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const pressed = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true, pressed: true });

async function expectGood(page: Page) {
  if (test.info().project.use.isMobile)
    expect(await problemsOnPhones(page)).toEqual([]);
  await expectAccessible(page);
}

test.afterEach(async ({ page }) => {
  await removeEverything(page);
});

test("choosing the best of similar photos", async ({ page }) => {
  test.setTimeout(180_000); // the first scan has to open the face models
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
  const files = [];
  for (const [name, side, moved] of [
    ["first.jpg", 1400, 0],
    ["second.jpg", 1400, 8],
    ["small.jpg", 1000, 0],
  ] as const)
    files.push({
      ...{ name, mimeType: "image/jpeg" },
      buffer: await draw(page, side, moved),
    });
  await page.getByLabel(text.addPhotos).setInputFiles(files);
  await expect(page.getByText(text.uploaded(3, 0))).toBeVisible();
  await button(page, text.close).click(); // it would cover a part of the next pages
  await expect
    .poll(
      async () => {
        const answer = await page.request.get("/api/lookalikes");
        const { groups } = (await answer.json()) as LookalikePage;
        return groups.map((group) => group.files);
      },
      { timeout: 120_000 },
    )
    .toEqual([3]);

  await page.getByRole("link", { name: words.tab, exact: true }).click();
  await expect(title(page)).toHaveText(words.title);
  const group = page.locator(".photo-grid a");
  await expect(group).toHaveCount(1);
  await expect(group).toContainText(words.filesIn(3, 3));
  await expectGood(page);

  await test.step("the favourite, with the keyboard", async () => {
    await group.focus();
    await page.keyboard.press("Enter");
    await expect(title(page)).toBeFocused();
    await expect(page.getByText(words.states.open)).toBeVisible();
    await expectGood(page);
    const favourite = words.buttonFor(words.favourite, 1);
    await button(page, favourite).focus();
    await page.keyboard.press("Enter");
    await expect(page.getByText(words.states.decided)).toBeVisible();
    await expect(pressed(page, favourite)).toBeFocused();
    await expectGood(page);
  });

  await test.step("keeping another one in the viewer", async () => {
    await page.locator(".photo-grid a").nth(1).focus();
    await page.keyboard.press("Enter");
    const viewer = page.locator("dialog.viewer");
    await expect(viewer.getByText(text.photoDetails)).toBeVisible();
    await expect(pressed(page, words.favourite)).toHaveCount(0);
    await page.keyboard.press("k");
    await expect(pressed(page, words.keepToo)).toBeVisible();
    await expectGood(page);
    await page.keyboard.press("Escape");
    await expect(viewer).toBeHidden();
    await expect(
      page.getByRole("heading", { name: words.keptPhotos }),
    ).toBeVisible();
    // The favourite and the one that is left still belong together.
    await expect(page.getByText(words.states.decided)).toBeVisible();
    await expectGood(page);
  });

  await test.step("the report", async () => {
    await page
      .getByRole("link", { name: words.toGroups, exact: true })
      .first()
      .click();
    await expect(
      page.getByText(words.nothing.open, { exact: true }),
    ).toBeVisible();
    await page.getByRole("link", { name: words.toReport(1) }).click();
    await expect(title(page)).toHaveText(words.reportTitle);
    const table = page.getByRole("table");
    await expect(table.getByText(words.stays, { exact: true })).toHaveCount(1);
    await expect(table.getByText(words.deleteInFace)).not.toHaveCount(0);
    await expectAccessible(page);
    // The table scrolls by itself, and never the page.
    expect(
      await page.evaluate(
        () =>
          document.documentElement.scrollWidth -
          document.documentElement.clientWidth,
      ),
    ).toBe(0);

    const waiting = page.waitForEvent("download");
    await page.getByRole("link", { name: words.download }).click();
    const download = await waiting;
    expect(download.suggestedFilename()).toMatch(/\.csv$/);
    const lines = (await readFile(await download.path(), "utf8")).trim();
    expect(lines.split("\n").length).toBeGreaterThan(2);
  });

  await test.step("taking everything back", async () => {
    await page.goBack();
    await page.getByRole("link", { name: words.show.decided(1) }).click();
    await page.locator(".photo-grid a").click();
    await button(page, words.buttonFor(words.keepToo, 2)).click();
    await expect(
      page.getByRole("heading", { name: words.keptPhotos }),
    ).toBeHidden();
    // Nobody has chosen between this one and the favourite since.
    await expect(page.getByText(words.states.newPhotos)).toBeVisible();
    await button(page, words.lookedAtAll).click();
    await expect(page.getByText(words.states.decided)).toBeVisible();
    await button(page, words.buttonFor(words.favourite, 1)).click();
    await expect(page.getByText(words.states.open)).toBeVisible();
  });
});
