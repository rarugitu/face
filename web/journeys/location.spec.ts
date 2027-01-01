import { expect, type Locator, type Page } from "@playwright/test";
import { en as text } from "../src/text/en";
import { expectAccessible, removeEverything } from "./faces";
import { test } from "./offline";
import { logIn } from "./owner";
import { addPhotosWithPlaces, coloursOnMap } from "./places";

const map = (page: Page) => page.getByRole("group", { name: text.map() });
const circle = (page: Page, photos: number, town: string) =>
  page.getByRole("button", { name: text.photosNear(photos, town) });
const headline = (page: Page) => page.getByRole("heading", { level: 2 });
const inGrid = (page: Page) => page.locator(".photo-grid a");

async function middleOf(element: Locator) {
  const box = await element.boundingBox();
  if (!box) throw new Error("It is hidden");
  return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
}

test.describe.configure({ timeout: 120_000 }); // each journey waits for a scan

test.beforeEach(async ({ page }) => {
  await logIn(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(text.photos);
  await addPhotosWithPlaces(page);
});
test.afterEach(async ({ page }) => {
  await removeEverything(page);
});

test("photos on the map, with only the keyboard", async ({ page }) => {
  await page.getByRole("link", { name: text.location, exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    text.location,
  );
  await expect(circle(page, 2, "Zakopane")).toBeVisible();
  await expect.poll(() => coloursOnMap(page)).toBeGreaterThan(5);

  await map(page).focus();
  // The circle is in the middle after choosing its country in the list.
  await page.getByRole("link", { name: text.withPhotos("Poland", 2) }).focus();
  await page.keyboard.press("Enter");
  await expect(headline(page)).toHaveText(text.photosIn(2, "Poland"));
  await expect(circle(page, 1, "Kraków")).toBeVisible();
  await expect(circle(page, 1, "Zakopane")).toBeVisible();

  await map(page).focus();
  for (let i = 0; i < 3; i++) await page.keyboard.press("-");
  const both = page.getByRole("button", { name: /^2 photos near/ });
  await expect(both).toBeVisible();
  const before = await middleOf(both);
  await page.keyboard.press("ArrowRight");
  const after = await middleOf(both);
  expect(before.x - after.x).toBeCloseTo(80, 0);

  await both.focus();
  await page.keyboard.press("Enter");
  await expect(headline(page)).toHaveText(/^2 photos near/);
  await expect(inGrid(page)).toHaveCount(2);
  await expect(page).toHaveURL(/\/location$/); // it does not say where
  await inGrid(page).first().focus();
  await page.keyboard.press("Enter");
  const viewer = page.locator("dialog.viewer");
  await expect(viewer.getByText("zakopane.jpg")).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(viewer.getByText("krakow.jpg")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(viewer).toBeHidden();
  await expect(inGrid(page).nth(1)).toBeFocused();

  // The same map and photos after reloading, and the country again with Back.
  const place = await middleOf(both);
  await page.reload();
  await expect(headline(page)).toHaveText(/^2 photos near/);
  await expect(both).toHaveAttribute("aria-current", "true");
  expect((await middleOf(both)).x).toBeCloseTo(place.x, 0);
  await page.goBack();
  await expect(headline(page)).toHaveText(text.photosIn(2, "Poland"));
  await expect(page).toHaveURL(/\?country=PL$/);
});

test("from the place of a photo to the map, and back", async ({ page }) => {
  await page.goto("/");
  await expect(inGrid(page).first()).toBeVisible();
  const viewer = page.locator("dialog.viewer");
  const place = viewer.getByRole("link", { name: /Zakopane/ });
  // The newest photos come first, and which ones have a place is up to the journey.
  for (const photo of await inGrid(page).all()) {
    await photo.click();
    await expect(viewer.getByText(".jpg").first()).toBeVisible();
    if (await place.isVisible()) break;
    await page.keyboard.press("Escape");
    await expect(viewer).toBeHidden();
  }
  const address = page.url();
  await place.click();
  await expect(page.getByRole("heading", { level: 1 })).toBeInViewport();
  await expect(headline(page)).toHaveText(text.photosNear(1, "Zakopane"));
  await expect(page).toHaveURL(/\/location$/); // it does not say where
  const zakopane = circle(page, 1, "Zakopane");
  await expect(zakopane).toHaveAttribute("aria-current", "true");
  await expect(zakopane).toBeInViewport();
  const at = await middleOf(zakopane);
  const middle = await middleOf(map(page));
  expect(Math.hypot(at.x - middle.x, at.y - middle.y)).toBeLessThan(3);
  await expect(inGrid(page)).toHaveCount(1);

  // From a photo that is open on top of the map, the map comes back into sight.
  await inGrid(page).click();
  await place.click();
  await expect(viewer).toBeHidden();
  await expect(zakopane).toBeInViewport();
  await page.goBack();
  await page.goBack();
  await page.goBack();
  await expect(page).toHaveURL(address);
  await expect(viewer).toBeVisible();
});

test("moving and zooming with the mouse", async ({ page }) => {
  await page.goto("/location?country=PL");
  const krakow = circle(page, 1, "Kraków");
  await expect(krakow).toBeVisible();
  const start = await middleOf(krakow);

  // Dragging a circle moves the map, and does not show its photos.
  await page.mouse.move(start.x, start.y);
  await page.mouse.down();
  await page.mouse.move(start.x + 60, start.y + 40, { steps: 5 });
  await page.mouse.up();
  const moved = await middleOf(krakow);
  expect(moved.x - start.x).toBeCloseTo(60, 0);
  expect(moved.y - start.y).toBeCloseTo(40, 0);
  await expect(headline(page)).toHaveText(text.photosIn(2, "Poland"));

  // What is under the mouse stays there.
  await page.mouse.wheel(0, -200);
  await expect(krakow).toBeVisible();
  const zoomed = await middleOf(krakow);
  expect(Math.hypot(zoomed.x - moved.x, zoomed.y - moved.y)).toBeLessThan(2);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
  await krakow.click();
  await expect(headline(page)).toHaveText(text.photosNear(1, "Kraków"));
  await expect(inGrid(page).first()).toBeInViewport();

  await page.getByRole("button", { name: text.showAllOnMap }).click();
  await expect(page.getByText(text.photosHere(3))).toBeVisible();
  await page.getByRole("link", { name: text.showNotOnMap() }).click();
  await expect(headline(page)).toHaveText(text.noTown.none(2));
});

test("the map is accessible in both colours", async ({ page }) => {
  await page.goto("/location");
  await expect(circle(page, 2, "Zakopane")).toBeVisible();
  await expectAccessible(page);
  await circle(page, 2, "Zakopane").click();
  await expect(inGrid(page)).toHaveCount(2);
  await page.getByText(text.townsIn("Poland", 2)).click();
  await expectAccessible(page);
  await page.goto("/location?town=1");
  await expect(headline(page)).toHaveText(text.placeIsEmpty);
  await expectAccessible(page);
});
