import { expect, type Locator, type Page } from "@playwright/test";
import { text } from "../src/text/en";
import { addPictures, expectAccessible, removeEverything } from "./faces";
import { test } from "./offline";
import { logIn, owner } from "./owner";

const FIRST = "the first password";
const OWN = "a password of my own";

const title = (page: Page) => page.getByRole("heading", { level: 1 });
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const link = (page: Page, name: string) =>
  page.getByRole("link", { name, exact: true });

/** Uses a button or link. Safari on a Mac skips these with Tab, depending on its settings. */
async function press(target: Locator, key = "Enter") {
  await target.focus();
  await target.press(key);
}

async function type(target: Locator, value: string) {
  await target.focus();
  await target.pressSequentially(value);
}

async function logInAs(page: Page, name: string, password: string) {
  await expect(title(page)).toHaveText(text.loginTitle);
  await type(page.getByLabel(text.name), name);
  await type(page.getByLabel(text.password), password);
  await page.keyboard.press("Enter");
}

async function createEve(page: Page) {
  await press(link(page, text.accounts));
  await expect(title(page)).toBeFocused();
  await type(page.getByLabel(text.name), "Eve");
  await type(page.getByLabel(text.firstPassword), FIRST);
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.accountCreated("Eve"))).toBeVisible();
  await expect(page.getByLabel(text.name)).toHaveValue("");
  await expect(page.getByText(text.accountStates.new)).toBeVisible();
}

async function chooseOwnPassword(page: Page) {
  await expect(title(page)).toHaveText(text.choosePasswordTitle);
  await expect(title(page)).toBeFocused();
  await type(page.getByLabel(text.newPassword), OWN);
  await type(page.getByLabel(text.repeatPassword), OWN);
  await page.keyboard.press("Enter");
  await expect(title(page)).toHaveText(text.photos);
}

test.beforeEach(async ({ page }) => {
  test.setTimeout(120_000); // the first scan has to open the face models
  await logIn(page);
  await expect(title(page)).toHaveText(text.photos);
});
test.afterEach(async ({ page }) => {
  await page.request.post("/api/login", { data: owner });
  await removeEverything(page);
  const { accounts } = (await (
    await page.request.get("/api/accounts")
  ).json()) as { accounts: { id: number; role: string }[] };
  for (const { id, role } of accounts)
    if (role === "family")
      await page.request.delete(`/api/accounts/${String(id)}`);
});

test("a family member corrects a face, and the owner undoes it, with only the keyboard", async ({
  page,
}) => {
  await addPictures(
    page,
    [{ looks: ["tall"] }, { looks: ["tall"], mirrored: true }],
    [2],
  );
  await press(link(page, text.people));
  await type(
    page.getByRole("combobox", { name: text.whoIsGroup(1), exact: true }),
    "Anna",
  );
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.named("Anna"))).toBeVisible();
  await createEve(page);
  await press(button(page, text.logOut));

  // Eve sees the same library, but not what is only for the owner.
  await logInAs(page, "eve", FIRST);
  await chooseOwnPassword(page);
  await expect(page.getByText(text.uploadedPhotos(2))).toBeVisible();
  await expect(page.getByText(text.deleteOnlyOwn)).toBeVisible();
  await expect(page.getByRole("button", { name: text.delete })).toHaveCount(0);
  await expect(link(page, text.folder)).toHaveCount(0);
  await expect(link(page, text.accounts)).toHaveCount(0);

  // She says that one of the faces is someone else.
  await press(link(page, text.people));
  await press(page.getByRole("link", { name: /^Anna/ }));
  await expect(title(page)).toHaveText("Anna");
  await press(page.getByRole("checkbox").first(), "Space");
  await press(button(page, text.moveFaces));
  await expect(page.getByRole("dialog").getByRole("combobox")).toBeFocused();
  await page.keyboard.type("Tom");
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.facesMoved(1, "Tom"))).toBeVisible();
  await press(button(page, text.logOut));

  await logInAs(page, owner.name, owner.password);
  await expect(title(page)).toHaveText(text.photos);
  await press(link(page, text.people));
  await press(page.getByRole("link", { name: /^Tom/ }));
  await expect(title(page)).toHaveText("Tom");
  await press(link(page, text.photoOfFace(1)));
  await press(button(page, text.faceHistory));
  const history = page.getByRole("dialog", { name: text.faceHistoryTitle });
  const eve = { by: "Eve", by_you: false };
  const said = text.whatWasSaid(eve, ["Tom"], ["Anna"], []);
  await expect(history.getByText(said)).toBeVisible();
  await press(button(page, text.undoWhat(said)));
  const now = history.getByText(text.faceIsNow({ name: "Anna" }, true));
  await expect(now).toBeFocused();
  await expect(history.getByText(/^Undone by you/)).toBeVisible();

  // Escape closes only the history. The photo behind it knows about the change.
  await page.keyboard.press("Escape");
  await expect(history).toBeHidden();
  await expect(button(page, text.faceHistory)).toBeFocused();
  await expect(link(page, text.aboutPerson("Anna"))).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("dialog.viewer")).toBeHidden();
  // The page of Tom loads again, and then starts at its title.
  await expect(title(page)).toHaveText("Tom");
  await expect(title(page)).toBeFocused();

  // Without her account, what she said stays, but not who she was.
  await press(link(page, text.accounts));
  await press(button(page, text.removeAccountOf("Eve")));
  await press(
    page.getByRole("dialog").getByRole("button", { name: text.removeAccount }),
  );
  await expect(page.getByText(text.accountRemoved("Eve"))).toBeVisible();
  await expect(
    page.getByRole("heading", { name: text.accountList(1) }),
  ).toBeFocused();
  await press(link(page, text.photos));
  await press(page.locator(".photo-grid a").first());
  await press(button(page, text.faceHistory));
  const nobody = { by: null, by_you: false };
  await expect(
    history.getByText(text.whatWasSaid(nobody, ["Tom"], ["Anna"], [])),
  ).toBeVisible();
});

test("a reset password ends the login of a family member", async ({ page }) => {
  await createEve(page);
  await press(button(page, text.logOut));
  await logInAs(page, "Eve", FIRST);
  await chooseOwnPassword(page);
  const cookies = await page.context().cookies();
  await page.context().clearCookies();

  await logIn(page);
  await press(link(page, text.accounts));
  await press(button(page, text.resetPasswordOf("Eve")));
  const dialog = page.getByRole("dialog");
  await expect(dialog.getByLabel(text.firstPassword)).toBeFocused();
  await page.keyboard.type("another first password");
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.passwordWasReset("Eve"))).toBeVisible();
  await expect(button(page, text.resetPasswordOf("Eve"))).toBeFocused();

  // The browser that Eve has used before.
  await page.context().clearCookies();
  await page.context().addCookies(cookies);
  await page.goto("/people");
  await logInAs(page, "Eve", "another first password");
  await expect(title(page)).toHaveText(text.choosePasswordTitle);
});

test("everything about accounts is accessible in both colours", async ({
  page,
}) => {
  await addPictures(
    page,
    [{ looks: ["tall"] }, { looks: ["tall"], mirrored: true }],
    [2],
  );
  await createEve(page);
  await expectAccessible(page);
  await press(button(page, text.resetPasswordOf("Eve")));
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await press(button(page, text.removeAccountOf("Eve")));
  await expectAccessible(page);
  await page.keyboard.press("Escape");
  await press(button(page, text.logOut));
  await logInAs(page, "Eve", FIRST);
  await expect(title(page)).toHaveText(text.choosePasswordTitle);
  await expectAccessible(page);
  await chooseOwnPassword(page);
  await expect(page.getByText(text.deleteOnlyOwn)).toBeVisible();
  await expectAccessible(page);

  await press(link(page, text.people));
  await type(
    page.getByRole("combobox", { name: text.whoIsGroup(1), exact: true }),
    "Anna",
  );
  await page.keyboard.press("Enter");
  await expect(page.getByText(text.named("Anna"))).toBeVisible();
  await press(link(page, text.photos));
  await press(page.locator(".photo-grid a").first());
  await press(button(page, text.faceHistory));
  await expect(page.getByText(text.undoExplanation)).toBeVisible();
  await expectAccessible(page);

  await page.goto("/accounts");
  await expect(page.getByText(text.onlyForOwner)).toBeVisible();
  await expectAccessible(page);
});
