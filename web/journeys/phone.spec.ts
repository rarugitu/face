import { expect, type Locator, type Page } from "@playwright/test";
import type { Person } from "../src/api";
import { en as text } from "../src/text/en";
import { addPictures, expectAccessible, removeEverything } from "./faces";
import { drag, pull } from "./fingers";
import { problemsOnPhones } from "./layout";
import { addMovie, playSomethingElse, removeMovie } from "./movie";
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

/** The open photo, and not the ones beside it. */
const picture = (page: Page) =>
  page.locator(".slide:not([aria-hidden]) .picture");

/** How wide the photo is on the page, and how far it is scrolled in full size. */
const look = (page: Page) =>
  picture(page).evaluate((element) => ({
    width: element.getBoundingClientRect().width,
    left: element.closest(".stage")?.scrollLeft ?? 0,
  }));

/** The number of the open photo. The address can be a moment ahead of the page. */
async function openPhoto(page: Page) {
  const address = await picture(page)
    .locator("img")
    .first()
    .getAttribute("src");
  return Number(/\/photos\/(\d+)/.exec(address ?? "")?.[1]);
}

/** The preview of the photo that waits after the open one. */
const nextPreview = (page: Page) =>
  page.locator('.slide:not([aria-hidden]) + .slide img[src$="/preview"]');

const isLoaded = (image: Locator) =>
  image.evaluate(
    (element: HTMLImageElement) => element.complete && element.naturalWidth > 0,
  );

/**
 * Follows this photo in every picture that the browser draws, until it lies still in the middle.
 * Returns how far from there it was, in pixels, and whether a loaded photo was open all the time.
 */
const follow = (image: Locator) =>
  image.evaluateHandle((element: HTMLImageElement) => {
    const stage = element.closest(".stage");
    const ways: number[] = [];
    const done = new Promise<{ ways: number[]; wasLoaded: boolean }>(
      (resolve) => {
        let wasLoaded = true;
        const middleOf = (box: DOMRect) => box.left + box.width / 2;
        const start = performance.now();
        const look = () => {
          const open = document.querySelector<HTMLImageElement>(
            ".slide:not([aria-hidden]) img",
          );
          wasLoaded &&= Boolean(open?.complete && open.naturalWidth);
          if (stage)
            ways.push(
              middleOf(element.getBoundingClientRect()) -
                middleOf(stage.getBoundingClientRect()),
            );
          const isThere = Math.abs(ways.at(-1) ?? 0) < 0.5 && open === element;
          if (isThere || performance.now() - start > 5000)
            resolve({ ways, wasLoaded });
          else requestAnimationFrame(look);
        };
        requestAnimationFrame(look);
      },
    );
    return { done };
  });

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
    const people = page.getByRole("group", { name: text.peopleInPhoto() });
    await expect(people).toBeVisible();
    await page.getByText(text.chosenPeople(text.peopleNotInPhoto(), [])).tap();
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
    const chosen = text.chosenPeople(text.peopleInPhoto(), NAMES);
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

  await test.step("the next photo comes in beside the open one", async () => {
    await expect(async () => {
      await button(page, text.previousPhoto).tap();
      await expect.poll(() => openPhoto(page), { timeout: 2000 }).toBe(first);
    }).toPass({ timeout: 15_000 });
    const next = nextPreview(page);
    await expect.poll(() => isLoaded(next)).toBe(true);
    await expect(next).not.toBeInViewport();
    const loads: string[] = [];
    page.on("request", (request) => {
      if (request.url().endsWith("/preview")) loads.push(request.url());
    });

    // It stops halfway, with the finger still on the photo.
    const lift = await pull(page, [beside(120), beside(-120)]);
    const current = picture(page);
    await expect(current).toBeInViewport();
    await expect(next).toBeInViewport();
    const [left, right] = [
      await current.boundingBox(),
      await next.boundingBox(),
    ];
    if (!left || !right) throw new Error("A photo is hidden");
    expect(right.x).toBeGreaterThanOrEqual(left.x + left.width + 15);
    expect(await openPhoto(page)).toBe(first);

    const element = await next.elementHandle();
    const following = await follow(next);
    await lift();
    const { ways, wasLoaded } = await following.evaluate(({ done }) => done);
    expect(wasLoaded).toBe(true);
    // It glides there, without a jump back.
    expect(ways.length).toBeGreaterThan(3);
    for (const [index, way] of ways.entries())
      expect(way).toBeLessThanOrEqual((ways[index - 1] ?? Infinity) + 1);
    expect(Math.abs(ways.at(-1) ?? 9)).toBeLessThan(0.5);
    // The photo that came in is the open one now, and nothing was loaded again.
    expect(
      await picture(page)
        .locator("img")
        .first()
        .evaluate((open, before) => open === before, element),
    ).toBe(true);
    expect(loads).toEqual([]);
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
    await expect(picture(page)).not.toHaveAttribute(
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

  await test.step("swiping on without waiting", async () => {
    await page.getByRole("link", { name: text.photos, exact: true }).tap();
    await expect(inGrid(page)).toHaveCount(4);
    const ids = await inGrid(page).evaluateAll((links) =>
      links.map((link) => Number(/\d+$/.exec(link.id)?.[0])),
    );
    await inGrid(page).first().tap();
    await expect(viewer(page).getByText(text.photoDetails)).toBeVisible();
    for (let count = 0; count < 3; count++) {
      const lift = await pull(page, [beside(60), beside(-60)]);
      await lift();
    }
    await expect.poll(() => openPhoto(page)).toBe(ids[3]);
    await page.goto("/");
  });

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

  const map = page.getByRole("group", { name: text.map() });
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

test("a movie on a phone", async ({ page, browserName }) => {
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
  const { movie } = await addMovie(page, "Anna");
  // None for tests knows the kind of movie that iPhones make.
  if (browserName === "chromium") await playSomethingElse(page);
  const player = viewer(page).locator("video");
  const now = () =>
    player.evaluate((video: HTMLVideoElement) => video.currentTime);
  try {
    await page.goto("/");
    await page.locator(`#photo-${String(movie)}`).tap();
    await expect(button(page, text.play)).toBeInViewport();
    await expectGoodOnPhones(page);

    // The list of moments is below the movie, which comes back into sight.
    const moment = button(page, text.playMoment("Anna", "0:10 – 0:11"));
    await moment.scrollIntoViewIfNeeded();
    await moment.tap();
    await expect.poll(now).toBeGreaterThanOrEqual(10);
    await expect(player).toBeInViewport({ ratio: 0.9 });
    await expectGoodOnPhones(page);

    const box = await player.boundingBox();
    if (!box) throw new Error("The movie is hidden");
    const swipe = (down: number) =>
      drag(page, [
        { x: box.x + box.width / 2 + 80, y: box.y + down },
        { x: box.x + box.width / 2 - 80, y: box.y + down },
      ]);
    await expect(button(page, text.nextPhoto)).toHaveAttribute(
      "aria-disabled",
      "false",
    );
    await test.step("the bottom belongs to the player", async () => {
      await swipe(box.height - 20);
      expect(await openPhoto(page)).toBe(movie);
      await expect(player).toHaveCount(1);
    });
    await test.step("a swipe leaves the movie, which stops", async () => {
      await swipe(box.height * 0.3);
      await expect.poll(() => openPhoto(page)).not.toBe(movie);
      await expect(player).toHaveCount(0);
      await expectGoodOnPhones(page);
    });
  } finally {
    await removeMovie(page);
  }
});

test("the other pages fit on a phone", async ({ page }) => {
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
  for (const [address, name] of [
    ["/people", text.people],
    ["/questions", text.questions],
    ["/similar", text.lookalikes.title],
    ["/similar/report", text.lookalikes.reportTitle],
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
