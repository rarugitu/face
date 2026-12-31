import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { expect, type Page } from "@playwright/test";
import { en as text } from "../src/text/en";
import { expectAccessible, removeEverything } from "./faces";
import { comesNext, logInThroughIam } from "./iam";
import { test } from "./offline";
import { logIn, owner } from "./owner";

const title = (page: Page) => page.getByRole("heading", { level: 1 });
const script = fileURLToPath(
  new URL("../../deploy/help-scan.sh", import.meta.url),
);

/** The real command, in its container, as `make help-scan` starts it. */
function startCommand(address: string) {
  const command = spawn(script, {
    env: { ...process.env, FACE: address, WORKERS: "1" },
    detached: true, // so that a signal reaches Docker too, as Ctrl+C does
  });
  let said = "";
  command.stdout.on("data", (part: Buffer) => (said += part.toString()));
  command.stderr.on("data", (part: Buffer) => (said += part.toString()));
  const ended = new Promise<number | null>((resolve) => {
    command.on("close", resolve);
  });
  const stop = () => {
    if (command.pid && command.exitCode === null)
      process.kill(-command.pid, "SIGINT");
  };
  return { said: () => said, ended, stop };
}

test.beforeEach(() => {
  test.setTimeout(120_000); // the command has to open the face models
});
test.afterEach(async ({ page }) => {
  await page.request.post("/api/login", { data: owner });
  await removeEverything(page);
});

test("the owner lets another computer help, with only the keyboard", async ({
  page,
  baseURL,
}) => {
  const command = startCommand(baseURL ?? "");
  try {
    // Whoever opens the page without a login comes back to it.
    await page.goto("/help-scan");
    await expect(title(page)).toHaveText(text.loginTitle);
    await logInThroughIam(page, "whoever this is there", "owner");
    await expect(title(page)).toHaveText(text.helpScan);
    await expect(page.getByText(text.helpScanWarning)).toBeVisible();
    await expect(page.getByText(text.noHelpers)).toBeVisible();
    await expectAccessible(page);

    const field = page.getByLabel(text.helpCode);
    await field.focus();
    await page.keyboard.type("BBBB-BBBB");
    await page.keyboard.press("Enter");
    await expect(page.getByRole("alert")).toHaveText(text.helpCodeWrong);
    await expectAccessible(page);

    await expect.poll(command.said, { timeout: 60_000 }).toMatch(/^Code: /m);
    const code = /^Code: (.+)$/m.exec(command.said())?.[1] ?? "";
    await field.fill("");
    await field.focus();
    await page.keyboard.type(code);
    await page.keyboard.press("Enter");
    await expect(page.getByText(text.helpAllowed)).toBeVisible();
    expect(await command.ended, command.said()).toBe(0);
    expect(command.said()).toContain("Nothing is left to scan.");
    await expect(page.getByText(text.noHelpers)).toBeVisible();
  } finally {
    command.stop();
  }
});

test("a password or another role is not enough", async ({ page }) => {
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
  await page.goto("/help-scan");
  await expect(page.getByText(text.helpNeedsIam)).toBeVisible();
  await expect(page.getByLabel(text.helpCode)).toHaveCount(0);
  await expectAccessible(page);
  await comesNext(page, "whoever this is there", ["owner"]);
  await page.getByRole("link", { name: text.loginWithIam }).press("Enter");
  await expect(page.getByLabel(text.helpCode)).toBeVisible();

  await page.context().clearCookies();
  await page.goto("/help-scan");
  await logInThroughIam(page, "Eve", "family");
  await expect(page.getByText(text.onlyForOwner)).toBeVisible();
  await expectAccessible(page);
  await page.request.post("/api/login", { data: owner });
  const { accounts } = (await (
    await page.request.get("/api/accounts")
  ).json()) as { accounts: { id: number; role: string }[] };
  for (const { id, role } of accounts)
    if (role === "family")
      await page.request.delete(`/api/accounts/${String(id)}`);
});
