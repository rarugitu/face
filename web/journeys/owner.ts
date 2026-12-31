import type { Page } from "@playwright/test";
import { en } from "../src/text/en";

export const owner = { name: "Owner", password: "a long password" };

export async function logIn(
  page: Page,
  password = owner.password,
  text: Pick<
    typeof en,
    "loginWithPassword" | "name" | "password" | "loginButton"
  > = en,
) {
  await page.goto("/");
  await page.getByText(text.loginWithPassword).click();
  await page.getByLabel(text.name).fill(owner.name);
  await page.getByLabel(text.password).fill(password);
  await page.getByRole("button", { name: text.loginButton }).click();
}
