import { language, text } from "../text";

const MEANINGLESS = [
  // From apps such as Photos on a Mac: A0180600-BAA2-435C-8CD9-1891BCE1FEF8_1.jpeg
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i,
  // From cameras and phones, also as a copy: IMG_1234.HEIC, DSC01234 (2).JPG,
  // PXL_20230701_123005123.MP.jpg, IMG-20230701-WA0001.jpg. Not when someone added a word.
  /^_?(?:IMG|MVIMG|CIMG|PXL|DSC[FN]?|GOPR|DJI|SAM|P)[-_]?E?\d{3,}(?:[-_ (~.]+(?:\d+|WA\d+|MP)\)?)*\.\w+$/i,
];

/** The file name, or the date and time when the name says nothing and the date is known. */
export function photoName(name: string, takenAt: string | null): string {
  if (!takenAt || !MEANINGLESS.some((kind) => kind.test(name))) return name;
  const time = new Date(takenAt).toLocaleString(language, {
    dateStyle: "long",
    timeStyle: "short",
  });
  return text.photoFrom(time);
}
