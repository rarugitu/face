import { useEffect, useState } from "react";
import { RequestFailed, type ResultPage } from "../api";
import { change } from "./searchAddress";
import type { Answer } from "./useSearch";

/** More pages of the same search, fetched to go on where the page on the screen ends. */
interface More {
  turn: number;
  newer: ResultPage[];
  older: ResultPage[];
}

/**
 * The results before and after the open one, also when they are on another page. Null when there is
 * nothing, and undefined when it is not known yet.
 */
export function useResultNeighbours(
  answer: Answer<ResultPage> | undefined,
  id: number | undefined,
  onLoggedOut: () => void,
  /** The same as for `useSearch`. */
  find: (query: string) => Promise<ResultPage>,
): { previous: number | null | undefined; next: number | null | undefined } {
  const [more, setMore] = useState<More>({ turn: 0, newer: [], older: [] });
  const page = answer?.outcome.kind === "found" ? answer.outcome.page : null;
  const { newer, older } =
    more.turn === answer?.turn ? more : { newer: [], older: [] };
  const pages = page ? [...newer, page, ...older] : [];
  const photos = pages.flatMap((one) => one.photos);
  const index = photos.findIndex((photo) => photo.id === id);
  const isFirst = index === 0;
  const isLast = index >= 0 && index === photos.length - 1;

  const query = answer?.query ?? "";
  const turn = answer?.turn ?? 0;
  const afterNewer = answer?.before?.at(-1 - newer.length);
  const afterOlder = pages.at(-1)?.next ?? undefined;
  const wantedNewer = isFirst ? afterNewer : undefined;
  const wantedOlder = isLast ? afterOlder : undefined;

  useEffect(() => {
    let isOld = false;
    function fetchPage(after: string, side: "newer" | "older") {
      const params = change(
        new URLSearchParams(query),
        [],
        after ? { after } : {}, // empty for the first page
      );
      find(params.toString()).then(
        (found) => {
          if (isOld) return;
          setMore((last) => {
            const known =
              last.turn === turn ? last : { turn, newer: [], older: [] };
            return side === "newer"
              ? { ...known, newer: [found, ...known.newer] }
              : { ...known, older: [...known.older, found] };
          });
        },
        (error: unknown) => {
          if (isOld) return;
          if (error instanceof RequestFailed && error.status === 401)
            onLoggedOut();
        },
      );
    }
    if (wantedNewer !== undefined) fetchPage(wantedNewer, "newer");
    if (wantedOlder !== undefined) fetchPage(wantedOlder, "older");
    return () => {
      isOld = true;
    };
  }, [onLoggedOut, query, turn, wantedNewer, wantedOlder, find]);

  if (id === undefined || !answer)
    return { previous: undefined, next: undefined };
  // Opened by its address, or no longer a result: there is no place to go on from.
  if (index < 0) return { previous: null, next: null };
  const beside = (step: number, isMore: boolean) =>
    photos[index + step]?.id ?? (isMore ? undefined : null);
  return {
    previous: isFirst
      ? beside(-1, afterNewer !== undefined)
      : (photos[index - 1]?.id ?? null),
    next: beside(1, afterOlder !== undefined),
  };
}
