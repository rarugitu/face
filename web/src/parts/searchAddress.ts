import type { NoTown, PhotoKind, SearchChoices } from "../api";
import { language } from "../text";
import { type Kinds, kindsOf } from "../text/kinds";

/** What someone has chosen in the search form. */
export interface Choice {
  people: number[];
  without: number[];
  /** Days such as 2023-07-01, or empty. */
  from: string;
  to: string;
  noDate: boolean;
  /** A country code, a reason for having no town, or empty. */
  place: string;
  /** The number of a town, or empty. */
  town: string;
  /** Only photos, only movies, or empty for both. */
  kind: PhotoKind | "";
}

export const isNoTown = (place: string | null): place is NoTown =>
  place === "none" || place === "no_town";

export const isKind = (kind: string): kind is PhotoKind =>
  kind === "photo" || kind === "movie";

export const isCountry = (place: string | null) =>
  /^[A-Z]{2}$/.test(place ?? "");

/** The last value counts, as on the server. */
export const lastOf = (params: URLSearchParams, name: string) =>
  params.getAll(name).at(-1) ?? "";

function idsOf(params: URLSearchParams, name: string): number[] {
  const ids = params.getAll(name).map(Number);
  return [...new Set(ids.filter((id) => Number.isSafeInteger(id) && id > 0))];
}

export const peopleIn = (params: URLSearchParams) => idsOf(params, "with");
export const peopleOutside = (params: URLSearchParams) =>
  idsOf(params, "without");

/** What a search is about, in a library with these photos and movies. */
export function kindsWanted(
  params: URLSearchParams,
  choices: SearchChoices | undefined,
): Kinds {
  const kind = lastOf(params, "kind");
  if (kind === "photo") return "photos";
  if (kind === "movie") return "movies";
  return kindsOf(choices?.photos ?? 0, choices?.movies);
}

const dayOf = (day: string) => (/^\d{4}-\d{2}-\d{2}$/.test(day) ? day : "");

/** Leaves out what cannot be chosen. The server is asked with the whole address, and complains. */
export function readChoice(
  params: URLSearchParams,
  countries: SearchChoices["countries"],
): Choice {
  const town = lastOf(params, "town");
  const country = lastOf(params, "country");
  const noTown = lastOf(params, "place");
  const kind = lastOf(params, "kind");
  let place = "";
  if (isCountry(country)) place = country;
  else if (isNoTown(noTown) && !town) place = noTown;
  else
    place =
      countries.find(({ towns }) => towns.some(({ id }) => String(id) === town))
        ?.code ?? "";
  return {
    people: peopleIn(params),
    without: peopleOutside(params),
    from: dayOf(lastOf(params, "from")),
    to: dayOf(lastOf(params, "to")),
    noDate: lastOf(params, "date") === "none",
    place,
    town,
    kind: isKind(kind) ? kind : "",
  };
}

export function writeChoice(choice: Choice): URLSearchParams {
  const params = new URLSearchParams();
  for (const id of choice.people) params.append("with", String(id));
  for (const id of choice.without) params.append("without", String(id));
  if (choice.noDate) params.set("date", "none");
  else {
    if (choice.from) params.set("from", choice.from);
    if (choice.to) params.set("to", choice.to);
  }
  if (isNoTown(choice.place)) params.set("place", choice.place);
  else {
    if (choice.place) params.set("country", choice.place);
    if (choice.town) params.set("town", choice.town);
  }
  if (choice.kind) params.set("kind", choice.kind);
  return params;
}

/** The same search with some parts removed and others set. It starts at its first page. */
export function change(
  params: URLSearchParams,
  remove: string[],
  set: Record<string, string> = {},
): URLSearchParams {
  const next = new URLSearchParams(params);
  for (const name of ["after", ...remove]) next.delete(name);
  for (const [name, value] of Object.entries(set)) next.set(name, value);
  return next;
}

/** The same search without some of the values that `name` has. */
export function removeValues(
  params: URLSearchParams,
  name: string,
  isRemoved: (value: string, index: number) => boolean,
): URLSearchParams {
  const next = change(params, [name]);
  params.getAll(name).forEach((value, index) => {
    if (!isRemoved(value, index)) next.append(name, value);
  });
  return next;
}

export function searchAddress(params: URLSearchParams): string {
  const query = params.toString();
  return query ? `/search?${query}` : "/search";
}

const namesIn = (language: string) =>
  new Intl.DisplayNames(language, { type: "region" });
// The map asks for all names each time it is drawn.
let countryNames = { language: "", names: namesIn("en") };

/** The browser knows the names, so nothing has to be asked elsewhere. */
export function countryName(code: string): string {
  if (countryNames.language !== language)
    countryNames = { language, names: namesIn(language) };
  return countryNames.names.of(code) ?? code;
}

export const dayName = (day: string) =>
  new Date(`${day}T00:00:00`).toLocaleDateString(language, {
    dateStyle: "long",
  });
