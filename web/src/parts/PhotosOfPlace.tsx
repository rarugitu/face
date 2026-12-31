import { type RefObject, useEffect, useEffectEvent } from "react";
import { previewAddress, type ResultPage } from "../api";
import { text } from "../text/en";
import { FaceLink } from "./FaceLink";
import { PhotoGrid } from "./PhotoGrid";
import { PhotoViewer } from "./PhotoViewer";
import { PHOTOS_ON_A_PAGE, ResultPages } from "./ResultPages";
import { lastOf } from "./searchAddress";
import { useResultNeighbours } from "./useResultNeighbours";
import { useSearch } from "./useSearch";
import type { useViewer } from "./useViewer";

/** The photos of a circle on the map, or of a place in the list. */
export function PhotosOfPlace<Found extends ResultPage>(props: {
  query: string;
  before: string[] | undefined;
  /** Must stay the same function, as for `useSearch`. */
  find: (query: string) => Promise<Found>;
  /** With the query that the page answers. */
  titleOf: (page: Found, query: string) => string;
  viewer: ReturnType<typeof useViewer>;
  /** What the page keeps in the history of the browser. */
  state: object;
  heading: RefObject<HTMLDivElement | null>;
  /** After each new answer, with its page if there is one. */
  onShown: (page: Found | undefined) => void;
  onPage: (after: string, before: string[] | undefined) => void;
  onLoggedOut: () => void;
}) {
  const { query, before: pagesBefore, find, viewer, onLoggedOut } = props;
  const { state, heading, onShown, onPage, titleOf } = props;
  const { answer, busy, again } = useSearch(
    ...([query, pagesBefore, onLoggedOut, find] as const),
  );
  const neighbours = useResultNeighbours(answer, viewer.id, onLoggedOut, find);
  const turn = answer?.turn ?? 0;
  const outcome = answer?.outcome;
  const found = outcome?.kind === "found" ? outcome.page : undefined;
  const shown = useEffectEvent(() => {
    onShown(found);
  });
  useEffect(() => {
    if (turn > 0) shown();
  }, [turn]);
  const after = lastOf(new URLSearchParams(answer?.query), "after");
  const before = after ? answer?.before : [];
  const pages = Math.ceil((found?.total ?? 0) / PHOTOS_ON_A_PAGE);
  let headline = "";
  if (outcome?.kind === "refused" || found?.total === 0)
    headline = text.placeIsEmpty;
  else if (found) headline = titleOf(found, answer?.query ?? "");

  return (
    <section className="results" aria-busy={busy}>
      {/* Always present, and read aloud once for each answer. */}
      <div role="status" tabIndex={-1} ref={heading}>
        {!answer && <p>{text.loading}</p>}
        {headline && (
          <div key={turn}>
            <h2>{headline}</h2>
            {found && found.total > 0 && found.photos.length === 0 && (
              <p>{text.pageEmpty}</p>
            )}
            {before && pages > 1 && (
              <p>
                {text.photoPage(
                  before.length + 1,
                  Math.max(pages, before.length + 1),
                )}
              </p>
            )}
          </div>
        )}
      </div>
      {outcome?.kind === "failed" && (
        <>
          <p className="problem" role="alert">
            {text.serverProblem}
          </p>
          <button type="button" onClick={again}>
            {text.tryAgain}
          </button>
        </>
      )}
      {found && found.total > 0 && (
        <>
          <PhotoGrid
            addressOf={viewer.addressOf}
            state={{ ...state, before: answer?.before }}
            photos={found.photos.map((photo) => ({
              id: photo.id,
              preview: previewAddress(photo.id),
              takenAt: photo.taken_at,
              copies: photo.copies,
            }))}
          />
          <ResultPages
            isFirst={!after}
            isKnown={!!before}
            isLast={!found.next}
            onNewer={() => {
              if (!busy)
                onPage(before?.at(-1) ?? "", before?.slice(0, -1) ?? []);
            }}
            onOlder={() => {
              if (!busy && found.next)
                onPage(found.next, before && [...before, after]);
            }}
          />
        </>
      )}
      {viewer.id !== undefined && (
        <PhotoViewer
          id={viewer.id}
          previous={neighbours.previous}
          next={neighbours.next}
          onMove={viewer.move}
          onClose={viewer.close}
          onLoggedOut={onLoggedOut}
          faceActions={(face, onChange) => (
            <FaceLink face={face} onChange={onChange} />
          )}
        />
      )}
    </section>
  );
}
