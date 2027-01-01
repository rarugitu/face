import { expect, type Page } from "@playwright/test";
import { en as text } from "../src/text/en";
import {
  addPictures,
  countFaces,
  countOpenQuestions,
  expectAccessible,
  removeEverything,
} from "./faces";
import { test } from "./offline";
import { logIn } from "./owner";

const question = (page: Page) =>
  page.getByRole("heading", { name: text.isThis("Anna") });

/** The page accepts an answer only once someone could have seen the face. */
async function lookAtFace(page: Page) {
  await expect(question(page)).toBeVisible();
  const picture = page.getByRole("img", { name: text.askedFace });
  await expect
    .poll(() =>
      picture.evaluate((image) => (image as HTMLImageElement).naturalWidth),
    )
    .toBeGreaterThan(0);
  await page.waitForTimeout(500);
}

test.afterEach(async ({ page }) => {
  await removeEverything(page);
});

test("answering and undoing with single keys", async ({ page }) => {
  test.setTimeout(120_000); // the first scan has to open the face models
  await logIn(page);
  // The software never puts two faces from one photo together. So the second face in the collage
  // stays on its own, and becomes a question once the group has a name.
  await addPictures(
    page,
    [{ looks: ["plain"] }, { looks: ["plain", "plain"], mirrored: true }],
    [2],
  );
  await page.getByRole("link", { name: text.people, exact: true }).click();
  await page.getByRole("combobox", { name: text.whoIsGroup(1) }).fill("Anna");
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.named("Anna"))).toBeVisible();

  await page.getByRole("link", { name: text.questions }).click();
  await lookAtFace(page);
  await expectAccessible(page);

  // The whole photo helps when the face alone does not.
  await page.keyboard.press(text.keys.wholePhoto);
  const viewer = page.locator("dialog.viewer");
  await expect(viewer.locator(".outline.asked")).toHaveText(text.maybe("Anna"));
  await expect(viewer.locator(".outline.beside")).toHaveCount(1);
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await expect(viewer).toBeHidden();
  await expect(
    page.getByRole("button", { name: text.wholePhoto }),
  ).toBeFocused();
  await expect(question(page)).toBeVisible();

  // Keys mean nothing to the page while a dialog is open.
  await page.getByRole("button", { name: text.changePassword }).focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await dialog.getByRole("button", { name: text.cancel }).focus();
  for (const key of Object.values(text.keys)) await page.keyboard.press(key);
  await page.waitForTimeout(500); // long enough for an answer to arrive
  await expect(dialog).toBeVisible();
  expect(await countOpenQuestions(page)).toBe(1);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(question(page)).toBeVisible();

  await page.keyboard.press(text.keys.yes);
  await expect(page.getByText(text.noQuestions)).toBeVisible();
  expect(await countFaces(page, "Anna")).toBe(3);

  await page.keyboard.press(text.keys.undo);
  await lookAtFace(page);
  await expect.poll(() => countOpenQuestions(page)).toBe(1);
  expect(await countFaces(page, "Anna")).toBe(2);

  // It is neither yes nor no, but someone who is not in the library yet.
  await page.keyboard.press(text.keys.someoneElse);
  await expect(dialog.getByRole("combobox")).toBeFocused();
  await expectAccessible(page);
  await page.keyboard.type("Eve");
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.noQuestions)).toBeVisible();
  await expect(page.getByText(text.yourAnswerWas("Eve"))).toBeVisible();
  expect(await countFaces(page, "Eve")).toBe(1);
  await page.keyboard.press(text.keys.undo);
  await lookAtFace(page);
  await expect.poll(() => countOpenQuestions(page)).toBe(1);

  await page.keyboard.press(text.keys.no);
  await expect(page.getByText(text.noQuestions)).toBeVisible();
  await page.reload();
  await expect(page.getByText(text.noQuestions)).toBeVisible();
  expect(await countOpenQuestions(page)).toBe(0);
  expect(await countFaces(page, "Anna")).toBe(2);
});
