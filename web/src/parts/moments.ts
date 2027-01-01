import type { FaceDetails } from "../api";
import { clockTime } from "./movieTimes";

/** Someone in a movie, with each time that they are seen, the first one first. */
export interface PersonInMovie {
  /** Empty for a face or a group that nobody has named. */
  name: string | null;
  /** Counts those without a name. */
  number: number;
  /** Someone searched for this person. */
  isWanted: boolean;
  moments: FaceDetails[];
}

const startOf = (face: FaceDetails) => face.seen_from_ms ?? 0;

/** First those who were searched for, then others with a name, and then the rest. */
export function peopleInMovie(
  faces: FaceDetails[],
  wanted: number[],
): PersonInMovie[] {
  const moments = [...faces].sort(
    (one, other) => startOf(one) - startOf(other) || one.id - other.id,
  );
  // A face that is in no group stands for itself.
  const groups = new Map<string, FaceDetails[]>();
  for (const face of moments) {
    const key = face.person
      ? `person ${String(face.person.id)}`
      : `face ${String(face.id)}`;
    groups.set(key, [...(groups.get(key) ?? []), face]);
  }
  const all = [...groups.values()].map((those) => {
    const person = those[0]?.person;
    return {
      name: person?.name ?? null,
      isWanted: person ? wanted.includes(person.id) : false,
      moments: those,
    };
  });
  const placeOf = (one: (typeof all)[number]) =>
    one.isWanted ? 0 : one.name === null ? 2 : 1;
  all.sort((one, other) => placeOf(one) - placeOf(other));
  let number = 0;
  return all.map((one) => ({ ...one, number: one.name ? 0 : ++number }));
}

/** The moment that an address is about: of this face, or else one at that time. */
export function momentAt(
  people: PersonInMovie[],
  at: number | undefined,
  face: number | undefined,
): FaceDetails | undefined {
  if (at === undefined) return undefined;
  const moments = people.flatMap((person) => person.moments);
  return (
    moments.find(({ id }) => id === face) ??
    moments.find(({ seen_from_ms }) => seen_from_ms === at) ??
    moments.find(
      (one) => startOf(one) <= at && at <= (one.seen_to_ms ?? startOf(one)),
    )
  );
}

/** Such as "0:12 – 0:40", or only one time for a moment of less than a second. */
export function timesOf(face: FaceDetails): string {
  const from = clockTime(startOf(face));
  const to = clockTime(face.seen_to_ms ?? startOf(face));
  return from === to ? from : `${from} – ${to}`;
}
