import type { PhotoDetails } from "../api";
import { text } from "../text/en";

/** Tells photos apart in words, such as "Photo from July 1, 2023". */
export function describePhoto(takenAt: string | null): string {
  if (!takenAt) return text.photoWithoutDate;
  const date = new Date(takenAt);
  return text.photoFrom(date.toLocaleDateString("en", { dateStyle: "long" }));
}

/** The same, with who is in it. */
export function describeWithFaces(photo: PhotoDetails): string {
  const names = photo.faces.flatMap(({ person }) => person?.name ?? []);
  return text.photoAndFaces(
    describePhoto(photo.taken_at),
    names,
    photo.faces.length - names.length,
  );
}
