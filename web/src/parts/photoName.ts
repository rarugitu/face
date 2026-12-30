import { text } from "../text/en";

// Apps such as Photos on a Mac give files names like A0180600-BAA2-435C-8CD9-1891BCE1FEF8_1.jpeg.
const MEANINGLESS =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;

/** The file name, or the date and time when the name says nothing and the date is known. */
export function photoName(name: string, takenAt: string | null): string {
  if (!takenAt || !MEANINGLESS.test(name)) return name;
  const time = new Date(takenAt).toLocaleString("en", {
    dateStyle: "long",
    timeStyle: "short",
  });
  return text.photoFrom(time);
}
