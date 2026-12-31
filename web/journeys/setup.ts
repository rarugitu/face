import AxeBuilder from "@axe-core/playwright";
import { expect } from "@playwright/test";
import { en as text } from "../src/text/en";
import { test } from "./offline";
import { owner } from "./owner";

test("the first visitor makes the owner account", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(
    text.setupTitle,
  );
  expect((await new AxeBuilder({ page }).analyze()).violations).toEqual([]);
  await page.getByLabel(text.name).fill(owner.name);
  await page.getByLabel(text.password, { exact: true }).fill(owner.password);
  await page.getByLabel(text.repeatPassword).fill(owner.password);
  await page.getByRole("button", { name: text.setupButton }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(text.photos);
});
