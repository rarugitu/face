import { expect, type Page } from "@playwright/test";
import type { Person } from "../src/api";
import { en as text } from "../src/text/en";
import { addPictures, expectAccessible, removeEverything } from "./faces";
import { drag } from "./fingers";
import { problemsOnPhones } from "./layout";
import { test } from "./offline";
import { logIn } from "./owner";
import { addPhotosWithPlaces } from "./places";

// Long enough to not fit next to anything.
const NAMES = ["Anna", "Tom-Wolfeschlegelsteinhausenbergerdorff"];

const title = (page: Page) => page.getByRole("heading", { level: 1 });
const headline = (page: Page) =>
  page.getByRole("status").getByRole("heading", { level: 2 });
const viewer = (page: Page) => page.locator("dialog.viewer");
const inGrid = (page: Page) => page.locator(".photo-grid a");
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });

async function expectGoodOnPhones(page: Page) {
  expect(await problemsOnPhones(page)).toEqual([]);
  await expectAccessible(page);
}

/** Gives names to the groups that the scanner made, and returns their numbers. */
async function nameEveryone(page: Page): Promise<number[]> {
  const answer = await page.request.get("/api/people?show=unnamed");
  const { people } = (await answer.json()) as { people: Person[] };
  for (const [index, name] of NAMES.entries()) {
    const id = String(people[index]?.id);
    const named = await page.request.put(`/api/people/${id}/name`, {
      data: { name },
    });
    expect(named.ok()).toBe(true);
  }
  return people.map(({ id }) => id);
}

/** How wide the photo is on the page, and how far it is scrolled in full size. */
const look = (page: Page) =>
  page.locator(".stage").evaluate((stage) => ({
    width: stage.firstElementChild?.getBoundingClientRect().width ?? 0,
    left: stage.scrollLeft,
  }));

/** The number of the open photo. The address can be a moment ahead of the page. */
async function openPhoto(page: Page) {
  const address = await page.locator(".stage img").first().getAttribute("src");
  return Number(/\/photos\/(\d+)/.exec(address ?? "")?.[1]);
}

test.beforeEach(() => {
  test.setTimeout(150_000); // the first scan has to open the face models
});
test.afterEach(async ({ page }) => {
  await removeEverything(page);
});

test("finding a photo of two people on a phone", async ({ page }) => {
  await page.goto("/");
  await expect(title(page)).toHaveText(text.loginTitle);
  await expectGoodOnPhones(page);
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
  await addPictures(
    page,
    [
      { looks: ["tall", "wide"] },
      { looks: ["tall", "wide"], mirrored: true },
      { looks: ["tall", "negative"] },
    ],
    [3, 2],
  );
  const [anna] = await nameEveryone(page);
  await button(page, text.close).tap();
  await expect(inGrid(page)).toHaveCount(4, { timeout: 60_000 });
  await expectGoodOnPhones(page);

  await test.step("searching for both", async () => {
    await page.getByRole("link", { name: text.search, exact: true }).tap();
    const people = page.getByRole("group", { name: text.peopleInPhoto });
    await expect(people).toBeVisible();
    await page.getByText(text.chosenPeople(text.peopleNotInPhoto, [])).tap();
    await page
      .getByLabel(text.country, { exact: true })
      .selectOption({ index: 0 });
    await expectGoodOnPhones(page);
    for (const name of NAMES) await people.getByText(name).tap();
    await button(page, text.searchButton).tap();
    await expect(headline(page)).toHaveText(text.photosFound(2));
    // The form has made room.
    await expect(page.getByRole("search")).toBeHidden();
    await expect(button(page, text.changeSearch)).toBeFocused();
    await expect(inGrid(page).first()).toBeInViewport({ ratio: 1 });
    await expectGoodOnPhones(page);
  });

  await test.step("the form comes back with the same choices", async () => {
    await button(page, text.changeSearch).tap();
    const chosen = text.chosenPeople(text.peopleInPhoto, NAMES);
    await expect(page.getByText(chosen)).toBeVisible();
    await expectGoodOnPhones(page);
    await button(page, text.changeSearch).tap();
    await expect(page.getByRole("search")).toBeHidden();
  });

  await inGrid(page).first().tap();
  await expect(viewer(page).getByText(text.photoDetails)).toBeVisible();
  await expectGoodOnPhones(page);
  const first = await openPhoto(page);
  const box = await page.locator(".stage").boundingBox();
  if (!box) throw new Error("The photo is hidden");
  const middle = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  const beside = (right: number, down = 0) => ({
    x: middle.x + right,
    y: middle.y + down,
  });

  await test.step("swiping to the next photo and back", async () => {
    const next = button(page, text.nextPhoto);
    await expect(next).toHaveAttribute("aria-disabled", "false");
    // Safari goes back with this one.
    await drag(page, [
      { x: 5, y: middle.y },
      { x: 250, y: middle.y },
    ]);
    await drag(page, [beside(0, 60), beside(20, -60)]);
    expect(await openPhoto(page)).toBe(first);

    await drag(page, [beside(80), beside(-80)]);
    await expect.poll(() => openPhoto(page)).not.toBe(first);
    const second = await openPhoto(page);
    // There is nothing after the last one.
    await expect(next).toHaveAttribute("aria-disabled", "true");
    await drag(page, [beside(80), beside(-80)]);
    expect(await openPhoto(page)).toBe(second);
    await drag(page, [beside(-80), beside(80)]);
    await expect.poll(() => openPhoto(page)).toBe(first);
    // Now and then, Chrome makes no click of a tap soon after a swipe. A second tap can do no harm,
    // because nothing comes after this photo.
    await expect(async () => {
      await next.tap();
      await expect.poll(() => openPhoto(page), { timeout: 2000 }).toBe(second);
    }).toPass({ timeout: 15_000 });
  });

  await test.step("zooming with two fingers", async () => {
    const whole = await look(page);
    await drag(page, [beside(-30), beside(-90)], [beside(30), beside(90)]);
    await expect(button(page, text.fullSize)).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await expect
      .poll(async () => (await look(page)).width / whole.width)
      .toBeCloseTo(3, 1);
    // Nothing is left of what the fingers did before the full size.
    await expect(page.locator(".picture")).not.toHaveAttribute(
      "style",
      /translate|transform/,
    );

    const before = await look(page);
    await drag(page, [beside(0), beside(-60)]);
    const after = await look(page);
    expect(Math.abs(after.left - before.left - 60)).toBeLessThan(1);
    // The page itself has not zoomed.
    expect(await page.evaluate(() => window.visualViewport?.scale)).toBe(1);
    await expectGoodOnPhones(page);

    await drag(page, [beside(-90), beside(-10)], [beside(90), beside(10)]);
    await expect(button(page, text.fullSize)).toHaveAttribute(
      "aria-pressed",
      "false",
    );
  });

  await test.step("full size with the button", async () => {
    const whole = await look(page);
    await button(page, text.fullSize).tap();
    await expect(viewer(page).locator('img[src$="/full"]')).toBeVisible();
    await expect(viewer(page).getByText(text.loadingFullSize)).toBeHidden();
    expect((await look(page)).width).toBeGreaterThan(whole.width * 1.5);
    await expectGoodOnPhones(page);
    await button(page, text.fullSize).tap();
    expect((await look(page)).width).toBeCloseTo(whole.width, 0);
  });

  await button(page, text.close).tap();
  await expect(viewer(page)).toBeHidden();
  await expect(headline(page)).toHaveText(text.photosFound(2));
  await expect(inGrid(page).nth(1)).toBeInViewport();

  await page.goto(`/people/${String(anna)}`);
  await expect(title(page)).toHaveText("Anna");
  await expect(page.getByRole("checkbox")).toHaveCount(3);
  await expectGoodOnPhones(page);
});

test("the map on a phone", async ({ page }) => {
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
  await addPhotosWithPlaces(page);
  await page.getByRole("link", { name: text.location, exact: true }).tap();
  const poland = page.getByRole("button", { name: /^2 photos near/ });
  await expect(poland).toBeVisible();
  await expectGoodOnPhones(page);

  const map = page.getByRole("group", { name: text.map });
  const middleOf = async (element: typeof map) => {
    const box = await element.boundingBox();
    if (!box) throw new Error("It is hidden");
    return { x: box.x + box.width / 2, y: box.y + box.height / 2 };
  };
  const top = () => page.evaluate(() => window.scrollY);

  await test.step("one finger moves the map and not the page", async () => {
    const before = await middleOf(poland);
    const { x, y } = await middleOf(map);
    await drag(page, [
      { x, y },
      { x: x + 40, y: y - 30 },
    ]);
    const after = await middleOf(poland);
    expect(after.x - before.x).toBeCloseTo(40, 0);
    expect(after.y - before.y).toBeCloseTo(-30, 0);
    expect(await top()).toBe(0);
  });

  await test.step("two fingers zoom", async () => {
    await page.goto("/location?country=PL");
    const krakow = page.getByRole("button", {
      name: text.photosNear(1, "Kraków"),
    });
    const zakopane = page.getByRole("button", {
      name: text.photosNear(1, "Zakopane"),
    });
    await expect(krakow).toBeVisible();
    const apart = async () =>
      (await middleOf(zakopane)).y - (await middleOf(krakow)).y;
    const before = await apart();
    const { x, y } = await middleOf(map);
    await drag(
      page,
      [
        { x: x - 60, y },
        { x: x - 40, y },
      ],
      [
        { x: x + 60, y },
        { x: x + 40, y },
      ],
    );
    await expect.poll(async () => (await apart()) / before).toBeCloseTo(2 / 3);
    // The page itself has not zoomed.
    expect(await page.evaluate(() => window.visualViewport?.scale)).toBe(1);
  });

  await test.step("a tap shows the photos below the map", async () => {
    await page.getByRole("button", { name: text.showAllOnMap }).tap();
    await poland.tap();
    await expect(page.getByRole("heading", { level: 2 })).toHaveText(
      /^2 photos near/,
    );
    await expect(inGrid(page).first()).toBeInViewport();
    expect(await top()).toBeGreaterThan(0);
    await page.getByText(text.countriesAndTowns).tap();
    await page.getByText(text.townsIn("Poland", 2)).tap();
    await expectGoodOnPhones(page);
    await inGrid(page).first().tap();
    await expect(viewer(page).getByText("zakopane.jpg")).toBeVisible();
    await button(page, text.close).tap();
    await expect(viewer(page)).toBeHidden();
  });

  await test.step("the page scrolls beside the map", async () => {
    // Playwright can only do this in Chromium.
    if (page.context().browser()?.browserType().name() !== "chromium") return;
    await page.evaluate(() => {
      window.scrollTo(0, 0);
    });
    const { x, y } = await middleOf(button(page, text.zoomIn));
    await drag(page, [
      { x: x + 5, y: y + 60 },
      { x: x + 5, y: y - 200 },
    ]);
    await expect.poll(top).toBeGreaterThan(100);
  });
});

test("the other pages fit on a phone", async ({ page }) => {
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
  for (const [address, name] of [
    ["/people", text.people],
    ["/questions", text.questions],
    ["/folder", text.folder],
    ["/storage", text.storage],
    ["/search/example", text.searchWithPhoto],
    ["/search?from=2023-07-02&to=2023-07-01", text.search],
  ] as const) {
    await page.goto(address);
    await expect(title(page)).toHaveText(name);
    await page.waitForLoadState("networkidle");
    // These are designed for computers, but nothing may be out of reach.
    const problems = await problemsOnPhones(page, { largeTargets: false });
    expect(problems, address).toEqual([]);
  }
});
