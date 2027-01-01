import { expect } from "@playwright/test";
import { expectAccessible } from "./faces";
import { test } from "./offline";

interface Manifest {
  display: string;
  start_url: string;
  icons: { src: string; sizes: string; type: string; purpose?: string }[];
}

test("D7: everything for installing Face is there before logging in", async ({
  page,
}) => {
  await page.goto("/");
  const link = page.locator('link[rel="manifest"]');
  const address = await link.getAttribute("href");
  const answer = await page.request.get(address ?? "");
  expect(answer.headers()["content-type"]).toContain(
    "application/manifest+json",
  );
  const { display, start_url, icons } = (await answer.json()) as Manifest;
  expect([display, start_url]).toEqual(["standalone", "/"]);
  expect(icons.map(({ purpose }) => purpose)).toContain("maskable");

  const apple = await page
    .locator('link[rel="apple-touch-icon"]')
    .getAttribute("href");
  for (const { src, sizes, type } of [
    ...icons,
    { src: apple ?? "", sizes: "180x180", type: "image/png" },
  ]) {
    const icon = await page.request.get(src);
    expect(icon.headers()["content-type"], src).toContain(type);
    const size = await page.evaluate(async (src) => {
      const image = new Image();
      image.src = src;
      await image.decode();
      return `${String(image.naturalWidth)}x${String(image.naturalHeight)}`;
    }, src);
    if (sizes !== "any") expect(size, src).toBe(sizes);
  }
});

test("D7: Chrome finds nothing wrong with it", async ({
  page,
  browserName,
}) => {
  test.skip(browserName !== "chromium", "only Chromium can say that");
  await page.goto("/");
  const browser = await page.context().newCDPSession(page);
  const { url, errors } = await browser.send("Page.getAppManifest");
  expect(url).toMatch(/\/app\.webmanifest$/);
  expect(errors).toEqual([]);
  const { installabilityErrors } = await browser.send(
    "Page.getInstallabilityErrors",
  );
  // The windows of the tests keep nothing, and such windows install nothing.
  expect(
    installabilityErrors
      .map(({ errorId }) => errorId)
      .filter((id) => id !== "in-incognito"),
  ).toEqual([]);
});

for (const { locale, title, again } of [
  { locale: "en-US", title: "No connection to Face", again: "Try again" },
  {
    locale: "pl-PL",
    title: "Brak połączenia z Face",
    again: "Spróbuj ponownie",
  },
])
  test.describe(`D7: without a connection, in ${locale}`, () => {
    test.use({ locale });

    test("Face says so, and opens by itself afterwards", async ({
      page,
      context,
    }) => {
      await page.goto("/");
      await page.evaluate(async () => {
        await navigator.serviceWorker.ready;
      });
      await page.reload(); // as when someone opens Face for the second time
      await context.setOffline(true);
      await page.goto("/people").catch(() => undefined);
      const heading = page.getByRole("heading", { name: title });
      await expect(heading).toBeVisible();
      await expectAccessible(page);
      await page.getByRole("button", { name: again }).click();
      await expect(heading).toBeVisible();
      expect(await page.evaluate(() => caches.keys())).toEqual([]);

      await context.setOffline(false);
      await expect(page.locator("#root")).toBeAttached();
      await expect(heading).toBeHidden();
      expect(new URL(page.url()).pathname).toBe("/people");
    });
  });
