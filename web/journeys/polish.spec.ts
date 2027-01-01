import { expect, type Page } from "@playwright/test";
import { en } from "../src/text/en";
import { pl as text } from "../src/text/pl";
import { addPictures, expectAccessible, removeEverything } from "./faces";
import { problemsOnPhones } from "./layout";
import { test } from "./offline";
import { logIn, owner } from "./owner";
import { addPhotosWithPlaces } from "./places";

// Every other journey is in English. This one is on computers and on phones.
test.use({ locale: "pl-PL" });

const NAME = "Łucja"; // no sentence may write it as "Łucji" or "Łucję"

const title = (page: Page) => page.getByRole("heading", { level: 1 });
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const link = (page: Page, name: string) =>
  page.getByRole("link", { name, exact: true });
const inGrid = (page: Page) => page.locator(".photo-grid a");
const viewer = (page: Page) => page.locator("dialog.viewer");

/** Polish words are longer. `largeTargets` is explained in layout.ts. */
async function expectFits(page: Page, largeTargets = true) {
  await expect(page.locator("html")).toHaveAttribute("lang", "pl");
  const before = page.viewportSize();
  if (!before) throw new Error("The page has no size");
  if (test.info().project.use.isMobile)
    expect(await problemsOnPhones(page, { largeTargets })).toEqual([]);
  else
    for (const width of [1440, 1024, 800, 600]) {
      await page.setViewportSize({ width, height: before.height });
      const tooWide = await page.evaluate(() =>
        [
          document.documentElement,
          ...document.querySelectorAll("header, nav, main, footer, dialog"),
        ]
          .filter((element) => element.scrollWidth > element.clientWidth + 1)
          .map((element) => element.tagName),
      );
      expect(tooWide, `${String(width)} pixels wide`).toEqual([]);
    }
  await page.setViewportSize(before);
  await expectAccessible(page);
}

test.beforeEach(() => {
  test.setTimeout(150_000); // the first scan has to open the face models
});
test.afterEach(async ({ page }) => {
  await page.request.post("/api/login", { data: owner });
  await removeEverything(page);
});

test("choosing the language before logging in", async ({ page }) => {
  await page.goto("/");
  await expect(title(page)).toHaveText(text.loginTitle);
  await expect(page).toHaveTitle(text.pageTitle(text.loginTitle));
  await expectFits(page);

  await button(page, "English").press("Enter");
  await expect(title(page)).toHaveText(en.loginTitle);
  await expect(page.locator("html")).toHaveAttribute("lang", "en");
  await expect(button(page, "English")).toBeFocused();
  await page.reload();
  await expect(title(page)).toHaveText(en.loginTitle);

  await button(page, "Polski").click();
  await expect(title(page)).toHaveText(text.loginTitle);
  await logIn(page, "a wrong password", text);
  await expect(page.getByRole("alert")).toHaveText(text.loginRefused);
  await expectFits(page);
});

test("naming and finding someone in Polish", async ({ page }) => {
  await logIn(page, owner.password, text);
  await expect(title(page)).toHaveText(text.photos);
  await addPictures(
    page,
    [{ looks: ["plain"] }, { looks: ["plain", "plain"], mirrored: true }],
    [2],
    text,
  );
  await button(page, text.close).click();
  await expect(inGrid(page)).toHaveCount(3, { timeout: 60_000 });
  await expectFits(page);

  await link(page, text.people).click();
  await expect(title(page)).toHaveText(text.people);
  await page.getByRole("combobox", { name: text.whoIsGroup(1) }).fill(NAME);
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.named(NAME))).toBeVisible();
  await button(page, text.close).click(); // the message is on top of the page
  await expectFits(page, false);

  await test.step("the questions and their keys", async () => {
    await page.getByRole("link", { name: text.questions }).click();
    await expect(
      page.getByRole("heading", { name: `Czy to ${NAME}?` }),
    ).toBeVisible();
    await expectFits(page, false);
    const picture = page.getByRole("img", { name: text.askedFace });
    await expect
      .poll(() =>
        picture.evaluate((image) => (image as HTMLImageElement).naturalWidth),
      )
      .toBeGreaterThan(0);
    await page.waitForTimeout(500); // nobody answers faster
    await page.keyboard.press("t");
    await expect(page.getByText(text.yourAnswer.yes)).toBeVisible();
    await expect(page.getByText(text.noQuestions)).toBeVisible();
    await page.keyboard.press("c");
    await expect(page.getByText(text.answerUndone)).toBeVisible();
  });

  await link(page, text.people).click();
  await page.getByRole("link", { name: new RegExp(`^${NAME}`) }).click();
  await expect(title(page)).toHaveText(NAME);
  await expect(page.getByText("2 zdjęcia", { exact: true })).toBeVisible();
  await page.getByRole("checkbox").first().check();
  await expectFits(page, false);
  for (const open of [text.moveFaces, text.rename, text.merge]) {
    await button(page, open).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await expectFits(page, false);
    await button(page, text.cancel).click();
  }

  await link(page, text.allPhotosOf(NAME)).click();
  await expect(title(page)).toHaveText(text.search);
  await expect(
    page.getByRole("heading", { name: "2 zdjęcia", exact: true }),
  ).toBeVisible();
  await expectFits(page);
  await inGrid(page).first().click();
  await expect(viewer(page).getByText(text.photoDetails)).toBeVisible();
  await expectFits(page);
  await button(page, text.faceHistory).first().click();
  const history = page.getByRole("dialog", { name: text.faceHistoryTitle });
  await expect(history.getByText(/^Ty: „To /).first()).toBeVisible();
  await expectFits(page, false);
});

test("the map in Polish", async ({ page }) => {
  await logIn(page, owner.password, text);
  await expect(title(page)).toHaveText(text.photos);
  await addPhotosWithPlaces(page);
  await link(page, text.location).click();
  await expect(
    page.getByRole("button", { name: /^2 zdjęcia w pobliżu: / }),
  ).toBeVisible();
  const places = page.locator("details.places");
  if (!(await places.evaluate((list) => (list as HTMLDetailsElement).open)))
    await page.getByText(text.countriesAndTowns).click();
  await link(page, "Polska (2)").click();
  await expect(
    page.getByRole("heading", { name: "Polska: 2 zdjęcia" }),
  ).toBeVisible();
  await expectFits(page);
  await inGrid(page).first().click();
  await expect(
    viewer(page).getByRole("heading", { name: /^Zdjęcie z 2 lipca 2023/ }),
  ).toBeVisible();
  await expect(viewer(page).getByText(/^W pobliżu: .*, Polska$/)).toBeVisible();
  await expectFits(page);
});

test("the other pages in Polish", async ({ page }) => {
  await logIn(page, owner.password, text);
  await expect(title(page)).toHaveText(text.photos);
  await button(page, text.changePassword).click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expectFits(page, false);
  for (const [address, name] of [
    ["/people", text.people],
    ["/questions", text.questions],
    ["/similar", text.lookalikes.title],
    ["/similar/report", text.lookalikes.reportTitle],
    ["/folder", text.folder],
    ["/storage", text.storage],
    ["/accounts", text.accounts],
    ["/help-scan", text.helpScan],
    ["/search/example", text.searchWithPhoto],
    ["/search?from=2023-07-02&to=2023-07-01", text.search],
    ["/nothing/here", text.notFoundTitle],
  ] as const) {
    await page.goto(address);
    await expect(title(page)).toHaveText(name);
    await page.waitForLoadState("networkidle");
    await expectFits(page, false);
  }
});
