// Draws the icons in public/ again, after a change to icon.svg: node icons.mjs
import { readFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const icon = readFileSync("public/icon.svg", "utf8");
// Phones cut the corners off by themselves.
const square = icon.replace(' rx="14"', "");
// Android can cut off more, and shows only what is near the middle for certain.
const small = square
  .replace(/(<rect[^>]*>)/, '$1<g transform="translate(8 8) scale(0.75)">')
  .replace("</svg>", "</g></svg>");

const browser = await chromium.launch();
for (const [name, size, source] of [
  ["icon-192", 192, icon],
  ["icon-512", 512, icon],
  ["icon-maskable", 512, small],
  ["apple-touch-icon", 180, square],
]) {
  const viewport = { width: size, height: size };
  const page = await browser.newPage({ viewport });
  await page.setContent(
    `<style>* { margin: 0 } svg { display: block; width: ${size}px }</style>${source}`,
  );
  await page.screenshot({ path: `public/${name}.png`, omitBackground: true });
}
await browser.close();
