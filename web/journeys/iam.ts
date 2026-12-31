import type { Page } from "@playwright/test";
import { en as text } from "../src/text/en";

/** The stand-in for iam that smoke-test.sh starts, see server/tests/fake_iam.py. */
export const IAM = process.env.FACE_IAM_ADDRESS ?? "http://127.0.0.1:18081";

/** Whoever goes to iam next is this person. */
export async function comesNext(page: Page, name: string, roles: string[]) {
  const data = { sub: `id of ${name}`, preferred_username: name, roles };
  await page.request.post(`${IAM}/person`, { data });
}

/** From the login page, with only the keyboard. */
export async function logInThroughIam(page: Page, name: string, role: string) {
  await comesNext(page, name, [role]);
  const link = page.getByRole("link", { name: text.loginWithIam });
  await link.focus();
  await link.press("Enter");
}
