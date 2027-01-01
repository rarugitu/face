import { useCallback, useEffect, useState } from "react";
import {
  findPhotos,
  RequestFailed,
  type ResultPage,
  type SearchPage,
} from "../api";

/** Why the server did not search. */
export interface Refusal {
  /** `SearchProblem` on the server, or "not_understood" when a part of the address is wrong. */
  problem: string;
  people: number[];
  /** The wrong parts of the address. `index` counts the values of a part that has several. */
  parts: { name: string; index?: number; tooLong: boolean }[];
}

export type Outcome<Found extends ResultPage = SearchPage> =
  | { kind: "found"; page: Found }
  | { kind: "refused"; refusal: Refusal }
  | { kind: "failed" };

export interface Answer<Found extends ResultPage = SearchPage> {
  /** What was asked, which is not always what the address bar says by now. */
  query: string;
  /** `after` of each page before this one. Unknown when someone opened a later page directly. */
  before: string[] | undefined;
  outcome: Outcome<Found>;
  /** A new number for each answer, even if it says the same as the last. */
  turn: number;
  attempt: number;
}

/** The server gives its own reasons as an object, and FastAPI gives a list of wrong parts. */
function readRefusal(detail: unknown): Refusal | undefined {
  if (Array.isArray(detail)) {
    const problems = detail as { type: string; loc: (string | number)[] }[];
    return {
      problem: "not_understood",
      people: [],
      parts: problems.map(({ type, loc: [, name, index] }) => ({
        name: String(name),
        ...(typeof index === "number" && { index }),
        tooLong: type === "too_long",
      })),
    };
  }
  if (typeof detail !== "object" || !detail || !("problem" in detail)) return;
  const { problem, people } = detail as { problem: string; people?: number[] };
  return { problem, people: people ?? [], parts: [] };
}

/**
 * Asks for what the address says. An answer that comes after a newer question is ignored. `find`
 * must stay the same function for as long as it searches for the same.
 */
export function useSearch<Found extends ResultPage>(
  query: string,
  before: string[] | undefined,
  onLoggedOut: () => void,
  find: (query: string) => Promise<Found>,
  /** Another number asks again, because something in the library has changed. */
  version = 0,
) {
  const [answer, setAnswer] = useState<Answer<Found>>();
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let isOld = false;
    function show(outcome: Outcome<Found>) {
      setAnswer((last) => ({
        ...{ query, before, outcome, attempt },
        turn: (last?.turn ?? 0) + 1,
      }));
    }
    find(query).then(
      (page) => {
        if (!isOld) show({ kind: "found", page });
      },
      (error: unknown) => {
        if (isOld) return;
        const failure = error instanceof RequestFailed ? error : undefined;
        if (failure?.status === 401) {
          onLoggedOut();
          return;
        }
        const refusal = readRefusal(failure?.detail);
        show(refusal ? { kind: "refused", refusal } : { kind: "failed" });
      },
    );
    return () => {
      isOld = true;
    };
  }, [query, before, attempt, onLoggedOut, find, version]);

  const again = useCallback(() => {
    setAttempt((last) => last + 1);
  }, []);
  const busy = answer?.query !== query || answer.attempt !== attempt;
  return { answer, busy, again };
}

type Count = Pick<ResultPage, "total" | "movies">;

/** How much other searches would find. Those that are not known yet are missing. */
export function useCounts(queries: string[]): Partial<Record<string, Count>> {
  const [counts, setCounts] = useState<Partial<Record<string, Count>>>({});
  const all = JSON.stringify(queries); // the same text for the same searches
  useEffect(() => {
    let isOld = false;
    for (const query of JSON.parse(all) as string[])
      findPhotos(query ? `${query}&limit=1` : "limit=1").then(
        ({ total, movies }) => {
          if (!isOld)
            setCounts((known) => ({ ...known, [query]: { total, movies } }));
        },
        () => {
          // The link still works without its number.
        },
      );
    return () => {
      isOld = true;
    };
  }, [all]);
  return counts;
}
