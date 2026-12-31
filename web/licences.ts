import { readFileSync } from "node:fs";
import type { Plugin } from "vite";

/** The licences of all packages that end up in the web interface. The bottom of every page links to it. */
export const LICENCES = "licences.txt";

/** The packages without a licence text in the list that Vite makes with "build.license". */
export function withoutText(list: string): string[] {
  return list
    .split(/^## /m)
    .slice(1)
    .filter((part) => !part.includes("\n") || !part.replace(/.*/, "").trim())
    .map((part) => part.trim());
}

/** The map is not a package, so Vite does not know about it. */
export const mapLicence = () =>
  `\n## Natural Earth, the outlines of the map (public domain)\n\n${readFileSync(
    new URL("src/map/LICENCE.txt", import.meta.url),
    "utf8",
  )}`;

/** Adds the licence of the map. Stops the build when a package has no licence text, because then we may not pass it on. */
export function needLicences(): Plugin {
  return {
    name: "need-licences",
    generateBundle: {
      order: "post",
      handler(_, files) {
        for (const file of Object.values(files))
          if (file.type === "asset" && file.fileName === LICENCES)
            file.source = file.source.toString() + mapLicence();
      },
    },
    writeBundle(_, files) {
      const list = Object.values(files).find(
        (file) => file.fileName === LICENCES,
      );
      if (list?.type !== "asset") throw new Error(`There is no ${LICENCES}`);
      const missing = withoutText(list.source.toString());
      if (missing.length > 0) {
        throw new Error(`No licence text found for ${missing.join(", ")}`);
      }
    },
  };
}
