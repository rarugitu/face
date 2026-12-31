import { expect, type Page } from "@playwright/test";
import { makePhoto } from "./photo";

/** Two near each other, one far away on the other side of the date line, and one that nobody knows. */
const PLACES = [
  { name: "krakow", day: "01", latitude: 50.0614, longitude: 19.9366 },
  { name: "zakopane", day: "02", latitude: 49.2992, longitude: 19.9496 },
  { name: "fiji", day: "03", latitude: -16.78, longitude: -179.99 },
];

/** Uploads photos with these places, and waits until they are on the map. */
export async function addPhotosWithPlaces(page: Page) {
  const photos = [
    ...PLACES.map(({ name, day, ...place }) => ({
      name,
      taken: { date: `2023:07:${day} 12:30:00`, ...place },
    })),
    { name: "nowhere", taken: undefined },
  ];
  for (const { name, taken } of photos) {
    const answer = await page.request.post(`/api/uploads?name=${name}.jpg`, {
      data: await makePhoto(taken),
      headers: { "Content-Type": "image/jpeg" },
    });
    expect(answer.status()).toBe(201);
  }
  await expect
    .poll(
      async () => {
        const answer = await page.request.get("/api/map/places");
        const places = (await answer.json()) as {
          photos: number;
          without_location: number;
        };
        return [places.photos, places.without_location];
      },
      { timeout: 90_000 },
    )
    .toEqual([3, 2]); // the photo in the connected folder has no place either
}

/** How many different colours are on the map. Without land, borders and names there is only one. */
export const coloursOnMap = (page: Page) =>
  page.locator(".map canvas").evaluate((canvas: HTMLCanvasElement) => {
    const { width, height } = canvas;
    const pixels = canvas.getContext("2d")?.getImageData(0, 0, width, height);
    return new Set(new Uint32Array(pixels?.data.buffer ?? new ArrayBuffer()))
      .size;
  });
