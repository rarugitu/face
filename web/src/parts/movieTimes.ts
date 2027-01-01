import type { Moment } from "../api";

/** The part of an address that says at which moment a movie opens, in thousandths of a second. */
const AT = "at";
/** The face that the moment is about, because several people can come at the same time. */
const FACE = "face";

/** Such as 0:12 or 1:05:30, as people know it from players. */
export function clockTime(ms: number): string {
  const seconds = Math.floor(ms / 1000);
  const two = (count: number) => String(count % 60).padStart(2, "0");
  const minutes = Math.floor(seconds / 60);
  return minutes < 60
    ? `${String(minutes)}:${two(seconds)}`
    : `${String(Math.floor(minutes / 60))}:${two(minutes)}:${two(seconds)}`;
}

/** In whole seconds, as `clockTime` shows them. Even the shortest movie does not take none. */
export const lengthInSeconds = (ms: number) =>
  Math.max(1, Math.floor(ms / 1000));

/** The same search behind an open photo, for a movie that opens at a moment. */
export function withMoment(
  search: string,
  at: number | null,
  face?: number,
): string {
  const params = new URLSearchParams(search);
  params.delete(AT);
  params.delete(FACE);
  if (at !== null) {
    params.set(AT, String(at));
    if (face !== undefined) params.set(FACE, String(face));
  }
  const query = params.toString();
  return query && `?${query}`;
}

/** The search without the moment, which is about the open movie and not about the list. */
export const withoutMoment = (search: string) => withMoment(search, null);

/** The moment in an address. Undefined when there is none, or when it makes no sense. */
export const momentIn = (search: string) => numberIn(search, AT);

/** The same for the face that it is about. */
export const faceIn = (search: string) => numberIn(search, FACE);

function numberIn(search: string, name: string): number | undefined {
  const value = new URLSearchParams(search).get(name) ?? "";
  return /^\d{1,15}$/.test(value) ? Number(value) : undefined;
}

/** The photo of a face, or the movie from when the face comes into view. */
export const addressOfFace = (
  face: Pick<Moment, "seen_from_ms"> & { photo_id: number; id?: number },
): string =>
  `/photos/${String(face.photo_id)}${withMoment("", face.seen_from_ms, face.id)}`;
