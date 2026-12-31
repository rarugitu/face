import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Locator, type Page } from "@playwright/test";
import { en as text } from "../src/text/en";
import { test } from "./offline";
import { logIn } from "./owner";

const astronaut = new URL(
  "../../server/tests/fixtures/astronaut.jpg",
  import.meta.url,
);

/** What a phone writes at the start of a photo that has to be turned a quarter to the right. */
const TURN_RIGHT = Buffer.concat([
  Buffer.from([0xff, 0xe1, 0, 34]),
  Buffer.from("Exif\0\0II*\0"),
  Buffer.from([8, 0, 0, 0, 1, 0, 0x12, 1, 3, 0, 1, 0, 0, 0, 6, 0, 0, 0]),
  Buffer.from([0, 0, 0, 0]),
]);

/**
 * The astronaut with an empty strip below, stored lying on its side like photos from phones. The
 * strip makes the photo taller than wide, so that a wrong turn shows.
 */
async function makeRotated(page: Page, photo: Buffer): Promise<Buffer> {
  const stored = await page.evaluate(async (data) => {
    const image = new Image();
    image.src = `data:image/jpeg;base64,${data}`;
    await image.decode();
    const canvas = document.createElement("canvas");
    canvas.width = image.width * 1.25; // the height, once it is upright
    canvas.height = image.width;
    const context = canvas.getContext("2d");
    if (!context) throw new Error("This browser cannot draw");
    context.fillStyle = "white";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.translate(0, canvas.height);
    context.rotate(-Math.PI / 2);
    context.drawImage(image, 0, 0);
    return canvas.toDataURL("image/jpeg", 0.95).split(",")[1] ?? "";
  }, photo.toString("base64"));
  const jpeg = Buffer.from(stored, "base64");
  return Buffer.concat([jpeg.subarray(0, 2), TURN_RIGHT, jpeg.subarray(2)]);
}

const viewer = (page: Page) => page.locator("dialog.viewer");
/** The open photo, and not the ones beside it. */
const open = (page: Page) => viewer(page).locator(".slide:not([aria-hidden])");
const preview = (page: Page) => open(page).locator('img[src$="/preview"]');
const fullSize = (page: Page) => viewer(page).locator('img[src$="/full"]');
const inGrid = (page: Page) => page.locator(".photo-grid a");

const sizeOf = (image: Locator) =>
  image.evaluate((element) => {
    const { complete, naturalWidth, naturalHeight } =
      element as HTMLImageElement;
    return complete ? [naturalWidth, naturalHeight] : [0, 0];
  });

/** Where the outline is on the photo: left, top, right and bottom, as fractions of the photo. */
async function outlineOn(page: Page): Promise<number[]> {
  const outline = open(page).locator(".outline");
  await expect(outline).toHaveCount(1);
  const face = await outline.boundingBox();
  const photo = await preview(page).boundingBox();
  if (!face || !photo) throw new Error("The photo or its outline is hidden");
  return [
    (face.x - photo.x) / photo.width,
    (face.y - photo.y) / photo.height,
    (face.x + face.width - photo.x) / photo.width,
    (face.y + face.height - photo.y) / photo.height,
  ];
}

function expectNear(actual: number[], expected: number[]) {
  expect(actual).toHaveLength(expected.length);
  for (const [index, value] of expected.entries())
    expect(Math.abs((actual[index] ?? 9) - value)).toBeLessThan(0.04);
}

async function expectNoAccessibilityProblems(page: Page) {
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
}

async function upload(page: Page, name: string, buffer: Buffer) {
  await page
    .getByLabel(text.addPhotos)
    .setInputFiles({ name, mimeType: "image/jpeg", buffer });
  const file = page.getByRole("listitem").filter({ hasText: name });
  await expect(file).toContainText(text.scanStates.done, { timeout: 60_000 });
}

test("looking at photos in the viewer", async ({ page }) => {
  test.setTimeout(150_000); // the first scan has to open the face models
  await logIn(page);
  // From the photo folder. The other journeys remove everything else they add.
  await expect(inGrid(page)).toHaveCount(1, { timeout: 60_000 });
  const photo = await readFile(astronaut);
  await upload(page, "astronaut.jpg", photo);
  await upload(page, "rotated.jpg", await makeRotated(page, photo));
  // The last one added comes first.
  await expect(inGrid(page)).toHaveCount(3);

  await test.step("opening a photo and seeing the outlined face", async () => {
    await inGrid(page).nth(1).focus();
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/\/photos\/\d+$/);
    await expect(viewer(page).getByText("astronaut.jpg")).toBeVisible();
    await expect(preview(page)).toHaveAccessibleName(
      text.photoAndFaces(text.photoWithoutDate, [], 1),
    );
    await expect.poll(() => sizeOf(preview(page))).toEqual([512, 512]);
    await expectNoAccessibilityProblems(page);
  });

  const upright = await outlineOn(page);
  const [left = 0, top = 0, right = 0, bottom = 0] = upright;

  await test.step("the outline fits at every window size", async () => {
    const before = page.viewportSize();
    for (const size of [
      { width: 500, height: 900 },
      { width: 1000, height: 350 },
    ]) {
      await page.setViewportSize(size);
      expectNear(await outlineOn(page), upright);
    }
    if (before) await page.setViewportSize(before);
  });

  await test.step("turning the outlines off", async () => {
    const button = viewer(page).getByRole("button", {
      name: text.outlineFaces,
    });
    await button.click();
    await expect(open(page).locator(".outline")).toHaveCount(0);
    await button.click();
    await expect(open(page).locator(".outline")).toHaveCount(1);
  });

  await test.step("a rotated photo", async () => {
    await page.keyboard.press("ArrowLeft");
    await expect(viewer(page).getByText("rotated.jpg")).toBeVisible();
    await expect.poll(() => sizeOf(preview(page))).toEqual([512, 640]);
    // The same face, on a photo that is taller by a quarter.
    const expected = [left, top / 1.25, right, bottom / 1.25];
    expectNear(await outlineOn(page), expected);

    // The browser turns the original by itself.
    await viewer(page).getByRole("button", { name: text.fullSize }).click();
    await expect.poll(() => sizeOf(fullSize(page))).toEqual([512, 640]);
    expectNear(await outlineOn(page), expected);
  });

  await test.step("looking around in full size", async () => {
    const before = page.viewportSize();
    await page.setViewportSize({ width: 700, height: 400 });
    const area = viewer(page).getByRole("group", { name: text.photoArea });
    const position = () => area.evaluate((element) => element.scrollTop);
    const start = await position();
    await page.keyboard.press("ArrowDown");
    await expect.poll(position).toBeGreaterThan(start);
    await expect(viewer(page).getByText("rotated.jpg")).toHaveCount(1);
    await expectNoAccessibilityProblems(page);
    await page.keyboard.press("Escape");
    await expect(fullSize(page)).toHaveCount(0);
    await expect(viewer(page)).toBeVisible();
    if (before) await page.setViewportSize(before);
  });

  await test.step("HEIC", async () => {
    await page.keyboard.press("ArrowRight");
    await expect(viewer(page).getByText("astronaut.jpg")).toBeVisible();
    const next = viewer(page).getByRole("button", { name: text.nextPhoto });
    await expect(next).toHaveAttribute("aria-disabled", "false");
    await page.keyboard.press("ArrowRight");
    await expect(viewer(page).getByText("one.heic")).toBeVisible();
    await expect(viewer(page).getByText(text.inTopFolder)).toBeVisible();
    await expect(next).toHaveAttribute("aria-disabled", "true");
    await viewer(page).getByRole("button", { name: text.fullSize }).click();
    await expect.poll(() => sizeOf(fullSize(page))).toEqual([64, 128]);
    // Blue, with a red corner at the top right once it is upright.
    const colors = await fullSize(page).evaluate((element) => {
      const canvas = document.createElement("canvas");
      canvas.width = 64;
      canvas.height = 128;
      const context = canvas.getContext("2d");
      context?.drawImage(element as HTMLImageElement, 0, 0);
      return [
        [8, 8],
        [56, 8],
        [8, 120],
        [56, 120],
      ].map(([x = 0, y = 0]) => {
        const [red = 0, , blue = 0] =
          context?.getImageData(x, y, 1, 1).data ?? [];
        return red > blue ? "red" : "blue";
      });
    });
    expect(colors).toEqual(["blue", "red", "blue", "blue"]);
    await page.keyboard.press("Escape");
  });

  await test.step("downloading the original", async () => {
    const waiting = page.waitForEvent("download");
    await viewer(page).getByRole("link", { name: text.download }).click();
    const download = await waiting;
    expect(download.suggestedFilename()).toBe("one.heic");
    const original = new URL("rotated.heic", astronaut);
    const saved = await readFile(await download.path());
    expect(saved.equals(await readFile(original))).toBe(true);
  });

  await test.step("closing returns to the photo in the grid", async () => {
    await page.keyboard.press("Escape");
    await expect(viewer(page)).toBeHidden();
    await expect(page).toHaveURL(/\/$/);
    await expect(inGrid(page).nth(2)).toBeFocused();
  });

  await test.step("a photo opens by its address", async () => {
    await inGrid(page).nth(1).click();
    await expect(viewer(page).getByText("astronaut.jpg")).toBeVisible();
    await page.reload();
    await expect(viewer(page).getByText("astronaut.jpg")).toBeVisible();
    await page.goto("/photos/999999");
    await expect(viewer(page).getByRole("alert")).toHaveText(text.unknownPhoto);
    await expectNoAccessibilityProblems(page);
    await viewer(page).getByRole("button", { name: text.close }).click();
    await expect(viewer(page)).toBeHidden();
  });

  // The other journeys expect to find only what they add themselves.
  for (const name of ["astronaut.jpg", "rotated.jpg"]) {
    await page.getByRole("button", { name: text.deletePhoto(name) }).click();
    await page
      .getByRole("dialog")
      .getByRole("button", { name: text.delete })
      .click();
    await expect(page.getByText(text.deleted(name))).toBeVisible();
  }
});
