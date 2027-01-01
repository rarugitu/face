import type { Person } from "../api";

const MOST_SUGGESTIONS = 6;

/** Small letters without accents, so that "lukasz" finds "Łukasz". */
export function simplify(name: string): string {
  return name
    .toLowerCase()
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .replaceAll("ł", "l")
    .trim();
}

/** People with this anywhere in their name, in the same order. */
export function findByName(people: Person[], typed: string): Person[] {
  const wanted = simplify(typed);
  return people.filter((person) =>
    simplify(person.name ?? "").includes(wanted),
  );
}

/** People with a word in their name that starts like this. Without a text, those with most photos. */
export function suggestPeople(people: Person[], typed: string): Person[] {
  const start = simplify(typed);
  const rank = (person: Person) => {
    const name = simplify(person.name ?? "");
    if (name.startsWith(start)) return 0;
    return name.includes(` ${start}`) ? 1 : 2;
  };
  return people
    .map((person) => ({ person, rank: rank(person) }))
    .filter((one) => one.rank < 2)
    .sort(
      (one, other) =>
        one.rank - other.rank || other.person.photos - one.person.photos,
    )
    .slice(0, MOST_SUGGESTIONS)
    .map((one) => one.person);
}

/** People with exactly this name, whatever its capitals and spaces. */
export function peopleCalled(people: Person[], typed: string): Person[] {
  const tidy = (name: string) =>
    name.normalize("NFC").trim().replace(/\s+/g, " ").toLowerCase();
  return people.filter((person) => tidy(person.name ?? "") === tidy(typed));
}
