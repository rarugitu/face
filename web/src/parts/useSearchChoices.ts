import { useCallback, useEffect, useState } from "react";
import {
  getPeople,
  getPerson,
  getSearchChoices,
  type Person,
  type SearchChoices,
} from "../api";
import { text } from "../text";

interface Loaded {
  choices: SearchChoices;
  named: Person[];
}

const nameless = (id: number): Person => ({
  ...{ id, name: text.personNotListed, hidden: false },
  ...{ faces: 0, photos: 0, movies: 0 },
  ...{ face_id: null, face_chosen: false },
});

/**
 * What there is to choose from. An address can also name people who are hidden, have no name or
 * are gone. `wanted` are the people in it, so that they can be shown and removed too.
 */
export function useSearchChoices(wanted: number[]) {
  const [loaded, setLoaded] = useState<Loaded | "problem">();
  const [others, setOthers] = useState<Person[]>([]);

  const load = useCallback(() => {
    Promise.all([getSearchChoices(), getPeople("named")]).then(
      ([choices, { people }]) => {
        setLoaded({ choices, named: people });
      },
      () => {
        setLoaded("problem");
      },
    );
  }, []);
  useEffect(load, [load]);

  const ready = loaded === "problem" ? undefined : loaded;
  const missing = ready
    ? wanted.filter((id) => !ready.named.some((person) => person.id === id))
    : [];
  const missingIds = missing.join(",");
  useEffect(() => {
    if (!missingIds) return;
    let isOld = false;
    for (const id of missingIds.split(",").map(Number))
      getPerson(id).then(
        (person) => {
          if (isOld) return;
          setOthers((known) => [
            ...known.filter((one) => one.id !== id),
            person,
          ]);
        },
        () => {
          // The search itself says when someone is gone.
        },
      );
    return () => {
      isOld = true;
    };
  }, [missingIds]);

  const people = [
    ...missing.map((id) => {
      const person = others.find((one) => one.id === id);
      if (!person) return nameless(id);
      return { ...person, name: person.name ?? text.personWithoutName };
    }),
    ...(ready?.named ?? []),
  ];
  const nameOf = (id: number) =>
    people.find((person) => person.id === id)?.name ?? text.personNotListed;
  return {
    choices: ready?.choices,
    failed: loaded === "problem",
    load,
    people,
    nameOf,
  };
}
