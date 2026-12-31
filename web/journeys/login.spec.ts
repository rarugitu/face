import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";
import { en as text } from "../src/text/en";
import { test } from "./offline";
import { logIn, owner } from "./owner";

const title = (page: Page) => page.getByRole("heading", { level: 1 });

async function expectNoAccessibilityProblems(page: Page) {
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations).toEqual([]);
}

test("logging in and out with only the keyboard", async ({ page }) => {
  await page.goto("/");
  await expect(title(page)).toBeFocused();
  // Past the way to iam. Safari on a Mac skips links with Tab, depending on its settings.
  await page.getByText(text.loginWithPassword).focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  await page.keyboard.type(owner.name);
  await page.keyboard.press("Tab");
  await page.keyboard.type(owner.password);
  await page.keyboard.press("Enter");
  await expect(title(page)).toHaveText(text.photos);
  await expect(title(page)).toBeFocused();

  await page.reload();
  await expect(title(page)).toHaveText(text.photos);

  await page.getByRole("button", { name: text.logOut }).focus();
  await page.keyboard.press("Enter");
  await expect(title(page)).toHaveText(text.loginTitle);
  await page.reload();
  await expect(title(page)).toHaveText(text.loginTitle);
});

test("a wrong password is refused", async ({ page }) => {
  await logIn(page, "a wrong password");
  await expect(page.getByRole("alert")).toHaveText(text.loginRefused);
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
});

test("the dialog keeps the keyboard inside and gives it back", async ({
  page,
}) => {
  await logIn(page);
  const open = page.getByRole("button", { name: text.changePassword });
  await open.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: text.changePassword });
  await expect(dialog.getByLabel(text.currentPassword)).toBeFocused();
  for (let presses = 0; presses < 8; presses++) {
    await page.keyboard.press("Tab");
    // Between the last and the first part, browsers may stop at their own buttons.
    const outside = page.locator("header :focus, main :focus, .skip:focus");
    await expect(outside).toHaveCount(0);
  }
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(open).toBeFocused();
});

test("changing the password", async ({ page }) => {
  async function change(current: string, next: string) {
    await page.getByRole("button", { name: text.changePassword }).click();
    const dialog = page.getByRole("dialog");
    await dialog.getByLabel(text.currentPassword).fill(current);
    await dialog.getByLabel(text.newPassword).fill(next);
    await dialog.getByLabel(text.repeatPassword).fill(next);
    await dialog.getByRole("button", { name: text.changePassword }).click();
    await expect(page.getByText(text.passwordChanged)).toBeVisible();
    await expect(dialog).toBeHidden();
    await page.getByRole("button", { name: text.close }).click();
  }
  const other = "an even longer password";
  await logIn(page);
  await change(owner.password, other);
  await change(other, owner.password); // for the other journeys
});

test("an unknown address says so", async ({ page }) => {
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
  await page.goto("/nothing/here");
  await expect(title(page)).toHaveText(text.notFoundTitle);
  await page.getByRole("link", { name: text.toPhotos }).click();
  await expect(title(page)).toHaveText(text.photos);
});

for (const colorScheme of ["light", "dark"] as const) {
  test(`every page is accessible in ${colorScheme} colours`, async ({
    page,
  }) => {
    await page.emulateMedia({ colorScheme });
    await logIn(page, "a wrong password");
    await expect(page.getByRole("alert")).toBeVisible();
    await expectNoAccessibilityProblems(page);
    await logIn(page);
    await expect(title(page)).toHaveText(text.photos);
    await expectNoAccessibilityProblems(page);
    await page.getByRole("button", { name: text.changePassword }).click();
    await expectNoAccessibilityProblems(page);
  });
}
