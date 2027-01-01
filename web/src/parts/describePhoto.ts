import type { ListedPhoto, PhotoDetails } from "../api";
import { language, text } from "../text";
import { peopleInMovie } from "./moments";
import { lengthInSeconds } from "./movieTimes";

/** Tells photos and movies apart in words, such as "Photo from July 1, 2023". */
export function describePhoto(
  photo: Pick<ListedPhoto, "taken_at" | "kind">,
): string {
  const isMovie = photo.kind === "movie";
  if (!photo.taken_at)
    return isMovie ? text.movieWithoutDate : text.photoWithoutDate;
  const date = new Date(photo.taken_at).toLocaleDateString(language, {
    dateStyle: "long",
  });
  return isMovie ? text.movieFrom(date) : text.photoFrom(date);
}

/** The same with the length of a movie, for a picture that shows it in another way. */
export function describeWithLength(
  photo: Pick<ListedPhoto, "taken_at" | "kind" | "length_ms">,
): string {
  const what = describePhoto(photo);
  return photo.length_ms === null
    ? what
    : text.withLength(what, lengthInSeconds(photo.length_ms));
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
  // In a movie, each person counts once, however often they are seen.
  const faces =
    photo.kind === "photo"
      ? photo.faces
      : peopleInMovie(photo.faces, []).flatMap((one) => one.moments[0] ?? []);
  const names = faces.flatMap(({ person }) => person?.name ?? []);
  return text.photoAndFaces(
    describeWithLength(photo),
    names,
    faces.length - names.length,
  );
}
