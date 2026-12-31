import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page } from "@playwright/test";
import { en } from "../src/text/en";

const astronaut = new URL(
  "../../server/tests/fixtures/astronaut.jpg",
  import.meta.url,
);

/**
 * How to change the only face we have. Stretched or as a negative, the face model takes it for
 * someone else: the similarity is below 0.4, and 0.8 or more for the same kind.
 */
type Look = "plain" | "tall" | "wide" | "negative";

interface Picture {
  /** Next to each other, each with one face. */
  looks: Look[];
  mirrored?: boolean;
  bright?: boolean;
}

/** Made while the test runs, so that the repo needs no more photos. The browser does the work. */
export async function draw(page: Page, picture: Picture): Promise<Buffer> {
  const source = (await readFile(astronaut)).toString("base64");
  const address = await page.evaluate(
    async ({ source, looks, mirrored, bright }) => {
      const bytes = Uint8Array.from(atob(source), (c) => c.charCodeAt(0));
      const face = await createImageBitmap(new Blob([bytes]));
      const sizes = looks.map((look) => ({
        look,
        width: face.width * (look === "wide" ? 2 : 1),
        height: face.height * (look === "tall" ? 1.8 : 1),
      }));
      const canvas = document.createElement("canvas");
      canvas.width = sizes.reduce((sum, { width }) => sum + width, 0);
      canvas.height = Math.max(...sizes.map(({ height }) => height));
      const context = canvas.getContext("2d");
      if (!context) throw new Error("no canvas");
      context.fillStyle = "white";
      context.fillRect(0, 0, canvas.width, canvas.height);
      let left = 0;
      for (const { look, width, height } of sizes) {
        context.save();
        context.translate(left + (mirrored ? width : 0), 0);
        context.scale(mirrored ? -1 : 1, 1);
        context.drawImage(face, 0, 0, width, height);
        if (look === "negative") {
          context.globalCompositeOperation = "difference";
          context.fillRect(0, 0, width, height);
        }
        context.restore();
        left += width;
      }
      if (bright) {
        context.globalAlpha = 0.25;
        context.fillRect(0, 0, canvas.width, canvas.height);
      }
      return canvas.toDataURL("image/jpeg", 0.92);
    },
    { source, ...picture },
  );
  return Buffer.from(address.slice(address.indexOf(",") + 1), "base64");
}

async function get<T>(page: Page, address: string): Promise<T> {
  const response = await page.request.get(address);
  expect(response.ok()).toBe(true);
  return (await response.json()) as T;
}

interface People {
  people: { id: number; name: string | null; faces: number }[];
}

/** Uploads the pictures, and waits until the scanner has made groups with this many faces. */
export async function addPictures(
  page: Page,
  pictures: Picture[],
  groups: number[],
  text: Pick<typeof en, "addPhotos" | "uploaded"> = en,
) {
  const files = [];
  for (const [index, picture] of pictures.entries())
    files.push({
      name: `picture-${String(index + 1)}.jpg`,
      mimeType: "image/jpeg",
      buffer: await draw(page, picture),
    });
  await page.getByLabel(text.addPhotos).setInputFiles(files);
  await expect(page.getByText(text.uploaded(files.length, 0))).toBeVisible();
  await expect
    .poll(
      async () => {
        const found = await get<People>(page, "/api/people?show=unnamed");
        return found.people.map((group) => group.faces);
      },
      { timeout: 60_000 },
    )
    .toEqual(groups);
}

/** How many faces belong to the person with this name. */
export async function countFaces(page: Page, name: string) {
  const { people } = await get<People>(page, "/api/people?show=named");
  return people.find((person) => person.name === name)?.faces;
}

export async function countPhotos(page: Page) {
  return (await get<{ photos: number }>(page, "/api/scan")).photos;
}

export async function countOpenQuestions(page: Page) {
  return (await get<{ open: number }>(page, "/api/questions?limit=0")).open;
}

/** Leaves an empty library for the next journey, also when this one failed halfway. */
export async function removeEverything(page: Page) {
  const { uploads } = await get<{ uploads: { id: number }[] }>(
    page,
    "/api/uploads",
  );
  for (const { id } of uploads)
    await page.request.delete(`/api/uploads/${String(id)}`);
  for (const show of ["named", "hidden"]) {
    const { people } = await get<People>(page, `/api/people?show=${show}`);
    for (const { id, name } of people)
      if (name) await page.request.delete(`/api/people/${String(id)}`);
  }
}

export async function expectAccessible(page: Page) {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    const { violations } = await new AxeBuilder({ page }).analyze();
    expect(violations, colorScheme).toEqual([]);
  }
}
