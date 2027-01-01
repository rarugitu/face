import { expect, type Locator, type Page } from "@playwright/test";
import { en as text } from "../src/text/en";
import {
  addPictures,
  countFaces,
  countPhotos,
  expectAccessible,
  removeEverything,
} from "./faces";
import { test } from "./offline";
import { logIn } from "./owner";

const title = (page: Page) => page.getByRole("heading", { level: 1 });
const field = (page: Page, group: number) =>
  page.getByRole("combobox", { name: text.whoIsGroup(group), exact: true });
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const face = (page: Page, number: number) =>
  page.getByRole("checkbox", {
    name: new RegExp(`^${text.faceNumber(number)}\\b`),
  });

/** Uses a button or link. Safari on a Mac skips these with Tab, depending on its settings. */
async function press(target: Locator, key = "Enter") {
  await target.focus();
  await target.press(key);
}

/** Three groups with 4, 3 and 2 faces. */
async function addThreeGroups(page: Page) {
  await addPictures(
    page,
    [
      { looks: ["tall", "wide", "negative"] },
      { looks: ["tall", "wide", "negative"], mirrored: true },
      { looks: ["tall", "wide"], bright: true },
      { looks: ["tall"], mirrored: true, bright: true },
    ],
    [4, 3, 2],
  );
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(120_000); // the first scan has to open the face models
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
});
test.afterEach(async ({ page }) => {
  await removeEverything(page);
});

test("naming, merging and correcting people with only the keyboard", async ({
  page,
}) => {
  await addThreeGroups(page);
  const photos = await countPhotos(page);
  await press(page.getByRole("link", { name: text.people, exact: true }));
  await expect(title(page)).toBeFocused();

  // One group after another, without leaving the fields.
  await field(page, 1).focus();
  await page.keyboard.type("Anna");
  await page.keyboard.press("Enter");
  await expect(field(page, 2)).toBeFocused();

  // The second group is Anna too.
  await page.keyboard.type("an");
  await expect(page.getByRole("option", { name: "Anna" })).toBeVisible();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(button(page, text.samePerson)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(field(page, 3)).toBeFocused();
  expect(await countFaces(page, "Anna")).toBe(7);

  await page.keyboard.type("Tom");
  await page.keyboard.press("Enter");
  await expect(button(page, text.updateList)).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.noGroups)).toBeVisible();

  // Until the list was updated, a person who just got a name is there twice.
  const anna = page.getByRole("link", { name: /^Anna/ });
  await expect(anna).toHaveCount(1);

  const find = page.getByRole("searchbox", { name: text.findPerson });
  await find.fill("TO");
  await expect(anna).toHaveCount(0);
  await expect(page.getByRole("link", { name: /^Tom/ })).toBeVisible();
  await expectAccessible(page);
  await find.fill("");

  // One of Anna's faces is Tom, and one is nobody we know.
  await press(anna);
  await expect(title(page)).toHaveText("Anna");
  await expect(title(page)).toBeFocused();
  await expect(page.getByRole("checkbox")).toHaveCount(7);
  await press(face(page, 1), "Space");
  await press(button(page, text.moveFaces));
  await expect(page.getByRole("dialog").getByRole("combobox")).toBeFocused();
  await page.keyboard.type("to");
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.facesMoved(1, "Tom"))).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(6);

  // That was a slip, so back and once more.
  await press(button(page, text.undo));
  await expect(page.getByText(text.undone)).toBeFocused();
  await expect(page.getByRole("checkbox")).toHaveCount(7);
  expect(await countFaces(page, "Tom")).toBe(2);
  await press(face(page, 1), "Space");
  await press(button(page, text.moveFaces));
  await page.keyboard.type("to");
  await expect(page.getByRole("option", { name: "Tom" })).toBeVisible();
  await page.keyboard.press("ArrowDown");
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.facesMoved(1, "Tom"))).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(6);
  await press(face(page, 1), "Space");
  await press(button(page, text.takeFacesAway("Anna")));
  await expect(page.getByText(text.facesTakenAway(1))).toBeVisible();
  await expect(page.getByRole("checkbox")).toHaveCount(5);
  expect(await countFaces(page, "Tom")).toBe(3);

  // Another face stands for Anna from now on.
  const automatic = button(page, text.pickAutomatically);
  await expect(automatic).toHaveAttribute("aria-disabled", "true");
  await press(face(page, 3), "Space");
  await press(button(page, text.useAsMainPicture));
  await expect(page.getByText(text.mainPictureChosen)).toBeVisible();
  await expect(button(page, text.useAsMainPicture)).toBeFocused();
  await expect(face(page, 3)).toHaveAccessibleName(
    new RegExp(text.isMainPicture),
  );
  const chosen = await page
    .locator("label", { has: face(page, 3) })
    .getByRole("img")
    .getAttribute("src");
  expect(chosen).toBeTruthy();
  const mainPicture = page.getByRole("img", {
    name: text.mainPicture,
    exact: true,
  });
  await expect(mainPicture).toHaveAttribute("src", chosen ?? "");

  // A name that is taken is not used without asking.
  await press(button(page, text.rename));
  await expect(page.getByLabel(text.name, { exact: true })).toBeFocused();
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type("tom");
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: text.sameNameTitle("tom") });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await press(button(page, text.rename));
  await page.keyboard.press("ControlOrMeta+A");
  await page.keyboard.type("Ania");
  await page.keyboard.press("Enter");
  await expect(title(page)).toHaveText("Ania");

  // The chosen picture is in the list too, until the app may pick one again.
  await press(page.getByRole("link", { name: text.people, exact: true }));
  const ania = page.getByRole("link", { name: /^Ania/ });
  await expect(ania.locator("img")).toHaveAttribute("src", chosen ?? "");
  await press(ania);
  await expect(page.getByText(text.mainPictureChosen)).toBeVisible();
  await press(automatic);
  await expect(page.getByText(text.mainPictureAutomatic)).toBeVisible();
  await expect(automatic).toBeFocused();

  // Deleting a person keeps the photos, also after opening the page again.
  await press(page.getByRole("link", { name: text.people, exact: true }));
  await press(page.getByRole("link", { name: /^Tom/ }));
  await expect(title(page)).toHaveText("Tom");
  await press(button(page, text.deletePerson));
  await expect(
    page.getByText(text.deletePersonExplanation("Tom")),
  ).toBeVisible();
  await press(
    page.getByRole("dialog").getByRole("button", { name: text.deletePerson }),
  );
  await expect(title(page)).toHaveText(text.people);
  await page.reload();
  await expect(page.getByRole("link", { name: /^Ania/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /^Tom/ })).toBeHidden();
  expect(await countPhotos(page)).toBe(photos);
  expect(await countFaces(page, "Ania")).toBe(5);
});

test("hiding strangers, and pages that everyone can use in both colours", async ({
  page,
}) => {
  await page.getByRole("link", { name: text.people, exact: true }).click();
  await expect(page.getByText(text.updateList)).toBeHidden();
  await expect(page.getByText(text.loading)).toBeHidden();
  await expectAccessible(page);

  await page.getByRole("link", { name: text.photos, exact: true }).click();
  await addThreeGroups(page);
  await page.getByRole("link", { name: text.people, exact: true }).click();
  await field(page, 1).fill("Anna");
  await page.keyboard.press("Enter");
  await expect(field(page, 2)).toBeFocused();
  await page.keyboard.type("Anna");
  await expect(page.getByRole("option")).toBeVisible();
  await page.keyboard.press("ArrowDown");
  await expect(page.getByRole("option")).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expectAccessible(page);
  await page.keyboard.press("Enter");
  await expect(button(page, text.samePerson)).toBeFocused();
  await expectAccessible(page);
  await page.keyboard.press("Escape");

  await press(button(page, text.chooseAll));
  await press(button(page, text.hideChosen(2)));
  await expect(page.getByText(text.groupsHidden(2))).toBeVisible();
  await press(button(page, text.showAgainWho(text.groupNumber(2))));
  await expect(field(page, 2)).toBeFocused();
  await press(page.getByText(text.hiddenPeople(1)));
  await expect(
    button(page, text.showAgainWho(text.groupWithoutName)),
  ).toBeVisible();
  await expectAccessible(page);

  await page.reload();
  await expect(page.getByText(text.hiddenPeople(1))).toBeVisible();
  await press(page.getByRole("link", { name: /^Anna/ }));
  await expect(title(page)).toHaveText("Anna");
  await press(face(page, 1), "Space");
  await press(button(page, text.useAsMainPicture));
  await expect(page.getByText(text.mainPictureChosen)).toBeVisible();
  await press(face(page, 1), "Space");
  await expect(page.getByText(text.confirmed).first()).toBeVisible();
  await expectAccessible(page);
  await press(button(page, text.moveFaces));
  await expectAccessible(page);
});
