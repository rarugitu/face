import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";
import type { Person } from "../src/api";
import { en as text } from "../src/text/en";
import { test } from "./offline";
import { logIn } from "./owner";
import { makePhoto } from "./photo";

const NAME = "Example Person";

/** What a journey has added, to be removed again. */
let uploads: number[] = [];
let person: number | undefined;

const headline = (page: Page) =>
  page.getByRole("status").getByRole("heading", { level: 2 });

async function upload(page: Page, name: string, photo: Buffer) {
  const answer = await page.request.post(`/api/uploads?name=${name}`, {
    data: photo,
    headers: { "Content-Type": "image/jpeg" },
  });
  expect(answer.status()).toBe(201);
  uploads.push(((await answer.json()) as { id: number }).id);
}

/** The group that the scanner makes from the two photos of the same face. */
async function findGroup(page: Page): Promise<number | undefined> {
  const answer = await page.request.get("/api/people?show=unnamed");
  const { people } = (await answer.json()) as { people: Person[] };
  return people.find((group) => group.photos === 2)?.id;
}

test.describe.configure({ timeout: 120_000 }); // each journey waits for a scan

test.beforeEach(async ({ page }) => {
  await logIn(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(text.photos);
  const taken = {
    date: "2023:07:01 12:30:00",
    latitude: 50.0614,
    longitude: 19.9366,
  };
  await upload(page, "krakow.jpg", await makePhoto(taken));
  await upload(page, "unknown.jpg", await makePhoto());
  await expect
    .poll(() => findGroup(page), { timeout: 90_000 })
    .not.toBeUndefined();
  const group = await findGroup(page);
  const named = await page.request.put(`/api/people/${String(group)}/name`, {
    data: { name: NAME },
  });
  expect(named.status()).toBe(200);
  person = ((await named.json()) as Person).id;
});

test.afterEach(async ({ page }) => {
  const [oldUploads, oldPerson] = [uploads, person];
  uploads = [];
  person = undefined;
  for (const id of oldUploads) {
    const answer = await page.request.delete(`/api/uploads/${String(id)}`);
    expect(answer.status()).toBe(204);
  }
  if (oldPerson === undefined) return;
  const answer = await page.request.delete(`/api/people/${String(oldPerson)}`);
  expect(answer.status()).toBe(204);
});

test("a search is opened again from its address", async ({ page }) => {
  await page.getByRole("link", { name: text.search, exact: true }).click();
  const people = page.getByRole("group", { name: text.peopleInPhoto() });
  const find = people.getByLabel(text.findPerson);
  await find.fill("example");
  await find.press("Enter");
  await expect(people.getByRole("checkbox", { name: NAME })).toBeChecked();
  await page.getByLabel(text.firstDay, { exact: true }).fill("2023-07-01");
  await page.getByLabel(text.lastDay, { exact: true }).fill("2023-07-01");
  await page.getByLabel(text.country, { exact: true }).selectOption("PL");
  await page
    .getByLabel(text.town, { exact: true })
    .selectOption({ label: text.withPhotos("Kraków", 1) });
  await page
    .getByRole("button", { name: text.searchButton, exact: true })
    .focus();
  await page.keyboard.press("Enter");
  await expect(headline(page)).toHaveText(text.photosFound(1));
  await expect(page).toHaveURL(/with=\d+&from=2023-07-01&to=2023-07-01/);

  const other = await page.context().newPage();
  await other.goto(page.url());
  await expect(headline(other)).toHaveText(text.photosFound(1));
  await expect(
    other.getByRole("img", { name: text.photoFrom("July 1, 2023") }),
  ).toBeVisible();
  await expect(
    other.getByText(text.chosenPeople(text.peopleInPhoto(), [NAME])),
  ).toBeVisible();
  await expect(other.getByLabel(text.firstDay, { exact: true })).toHaveValue(
    "2023-07-01",
  );
  await expect(other.getByLabel(text.country, { exact: true })).toHaveValue(
    "PL",
  );
  await other.close();

  // The other photo shows the same person, but nobody knows when and where.
  const lack = { date: "none", place: "none" } as const;
  await expect(page.getByText(text.leftOut(1, lack))).toBeVisible();
  await page.getByRole("link", { name: text.showLeftOut(lack) }).click();
  await expect(
    page.getByRole("img", { name: text.photoWithoutDate }),
  ).toBeVisible();
  await page.goBack();
  await expect(
    page.getByRole("img", { name: text.photoFrom("July 1, 2023") }),
  ).toBeVisible();
});

test("from a result to its photo, the person in it, and all their photos", async ({
  page,
}) => {
  await page.goto(`/search?with=${String(person)}`);
  await expect(headline(page)).toHaveText(text.photosFound(2));
  await page
    .getByRole("link", { name: text.photoFrom("July 1, 2023") })
    .click();
  const viewer = page.locator("dialog.viewer");
  await expect(viewer.getByText("krakow.jpg")).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(viewer.getByText("unknown.jpg")).toBeVisible();
  await expect(page).toHaveURL(/\/search\/photos\/\d+\?with=\d+$/);
  await page.keyboard.press("Escape");
  await expect(viewer).toBeHidden();
  await expect(
    page.getByRole("link", { name: text.photoWithoutDate }),
  ).toBeFocused();

  await page.keyboard.press("Enter");
  await viewer.getByRole("link", { name: text.aboutPerson(NAME) }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(NAME);
  await page.getByRole("link", { name: text.photoOfFace(1) }).click();
  await expect(viewer.getByText(NAME)).not.toHaveCount(0);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(NAME);
  await page.getByRole("link", { name: text.allPhotosOf(NAME) }).click();
  await expect(headline(page)).toHaveText(text.photosFound(2));
});

test("an empty result explains what to change", async ({ page }) => {
  await page.goto(
    `/search?with=${String(person)}&from=1990-01-01&to=1990-12-31`,
  );
  await expect(headline(page)).toHaveText(text.nothingFound());
  const days = text.conditions.days("January 1, 1990", "December 31, 1990");
  await page
    .getByRole("link", { name: text.removeCondition(days, 2) })
    .press("Enter");
  await expect(headline(page)).toHaveText(text.photosFound(2));
  await expect(page).toHaveURL(new RegExp(`/search\\?with=${String(person)}$`));
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`searching is accessible in ${colorScheme} colours`, async ({
    page,
  }) => {
    async function expectNoProblems() {
      await expect(page.getByRole("search")).toBeVisible();
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(violations).toEqual([]);
    }
    await page.emulateMedia({ colorScheme });
    await page.goto("/search");
    await expect(headline(page)).toBeVisible();
    await page
      .getByText(text.chosenPeople(text.peopleNotInPhoto(), []))
      .click();
    await expect(
      page.getByRole("group", { name: text.peopleNotInPhoto() }),
    ).toBeVisible();
    await expectNoProblems();

    await page.goto(`/search?with=${String(person)}&country=PL`);
    await expect(headline(page)).toHaveText(text.photosFound(1));
    await expectNoProblems();

    await page.goto(`/search?without=${String(person)}&country=PL`);
    await expect(headline(page)).toHaveText(text.nothingFound());
    await expectNoProblems();

    await page.goto("/search?from=2023-07-02&to=2023-07-01");
    await expect(headline(page)).toHaveText(text.datesReversed);
    await expectNoProblems();
  });
}
