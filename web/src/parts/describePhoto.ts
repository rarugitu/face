import type { PhotoDetails } from "../api";
import { language, text } from "../text";

/** Tells photos apart in words, such as "Photo from July 1, 2023". */
export function describePhoto(takenAt: string | null): string {
  if (!takenAt) return text.photoWithoutDate;
  const date = new Date(takenAt);
  return text.photoFrom(
    date.toLocaleDateString(language, { dateStyle: "long" }),
  );
}

export function describeFolder(folder: string | null): string {
  if (folder === null) return text.inUploads;
  return folder ? text.inFolder(folder) : text.inTopFolder;
}

/** Such as HEIC. Empty when the name of the file does not say it. */
export function formatOf(file: string | undefined): string {
  const ending = /\.([a-z]+)$/i.exec(file ?? "")?.[1]?.toUpperCase() ?? "";
  return { JPG: "JPEG", JPE: "JPEG", HEIF: "HEIC" }[ending] ?? ending;
}

/** Like `describePhoto`, with who is in it. */
export function describeWithFaces(photo: PhotoDetails): string {
  const names = photo.faces.flatMap(({ person }) => person?.name ?? []);
  return text.photoAndFaces(
    describePhoto(photo.taken_at),
    names,
    photo.faces.length - names.length,
  );
}
