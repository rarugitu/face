import { type ReactNode, useLayoutEffect, useRef } from "react";
import { Link } from "react-router";
import type { SimilarPage, SimilarPhoto, SimilarToFace } from "../api";
import { text } from "../text";
import { FaceLink } from "./FaceLink";
import { addressOfFace, clockTime } from "./movieTimes";
import { PhotoGrid } from "./PhotoGrid";
import { PhotoViewer } from "./PhotoViewer";
import { PHOTOS_ON_A_PAGE, ResultPages } from "./ResultPages";
import { lastOf } from "./searchAddress";
import { useResultNeighbours } from "./useResultNeighbours";
import { useSearch } from "./useSearch";
import { useViewer } from "./useViewer";

/** Which page of the results to show. */
export interface PagePlace {
  /** `after=…`, or empty for the first page. */
  query: string;
  /** `after` of each page before this one, if they are known. */
  before: string[] | undefined;
}

/** Leads to where the face of the example is from. */
function ExampleLink(props: { photo_id: number; seen_from_ms: number | null }) {
  const { seen_from_ms } = props;
  return (
    <p>
      <Link to={addressOfFace(props)}>
        {seen_from_ms === null
          ? text.photoOfExample
          : text.movieOfExample(clockTime(seen_from_ms))}
      </Link>
    </p>
  );
}

/** Photos with faces that look like an example, and the viewer on top of them. */
export function SimilarPhotos(props: {
  /** Has to stay the same function for as long as the example does. */
  find: (query: string) => Promise<SimilarPage & Partial<SimilarToFace>>;
  place: PagePlace;
  onPlace: (place: PagePlace) => void;
  /** The address of the page that these photos are on. */
  address: string;
  /** False when nothing about this search may be stored, not even by the browser. */
  inHistory: boolean;
  /** What the page calls the example, if it has to be told apart from others. */
  example?: string | undefined;
  /** For choosing the similar faces. */
  below?: (photo: SimilarPhoto) => ReactNode;
  /** Another number searches again. */
  version?: number;
  onLoggedOut: () => void;
}) {
  const { find, place, address, example, onLoggedOut } = props;
  const { answer, busy, again } = useSearch(
    place.query,
    place.before,
    onLoggedOut,
    find,
    props.version,
  );
  const viewer = useViewer(address, `${address}/photos`);
  const neighbours = useResultNeighbours(answer, viewer.id, onLoggedOut, find);

  const status = useRef<HTMLDivElement>(null);
  const turn = answer?.turn ?? 0;
  useLayoutEffect(() => {
    // The focus was on a button that has just disappeared.
    if (turn > 1 && document.activeElement === document.body)
      status.current?.focus({ preventScroll: true });
  }, [turn]);

  const outcome = answer?.outcome;
  const found = outcome?.kind === "found" ? outcome.page : undefined;
  const headline = found && text.similarFound(found.total, found.movies);
  const problem =
    outcome?.kind === "refused" ? outcome.refusal.problem : undefined;
  const after = lastOf(new URLSearchParams(answer?.query), "after");
  const before = after ? answer?.before : [];
  const pages = Math.ceil((found?.total ?? 0) / PHOTOS_ON_A_PAGE);

  function open(next: string, pagesBefore: string[] | undefined) {
    props.onPlace({
      query: next && new URLSearchParams({ after: next }).toString(),
      before: pagesBefore,
    });
  }

  return (
    <section className="results" aria-busy={busy}>
      {/* Always present, and read aloud once for each answer. */}
      <div role="status" tabIndex={-1} ref={status}>
        {!answer && <p>{text.loading}</p>}
        {(found ?? problem) && (
          <div key={turn}>
            <h2>
              {headline
                ? example
                  ? text.similarFoundFor(example, headline)
                  : headline
                : (text.similarProblems[problem ?? ""] ?? text.similarRefused)}
            </h2>
            {found && found.total > 0 && found.photos.length === 0 && (
              <p>{text.pageEmpty}</p>
            )}
            {found && before && pages > 1 && (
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
      {problem && place.query && (
        <button
          type="button"
          onClick={() => {
            open("", []);
          }}
        >
          {text.firstPage}
        </button>
      )}
      {found && (
        <>
          <p>{found.total > 0 ? text.onlySimilar : text.nothingSimilar}</p>
          {props.below && found.photos.length > 0 && (
            <p>{text.chooseSimilar}</p>
          )}
          {found.ruled_out > 0 && (
            <p>{text.ruledOut(found.ruled_out, found.ruled_out_movies)}</p>
          )}
          {found.photo_id !== undefined && (
            <ExampleLink
              photo_id={found.photo_id}
              seen_from_ms={found.seen_from_ms ?? null}
            />
          )}
          {found.photos.length > 0 && (
            <PhotoGrid
              addressOf={viewer.addressOf}
              below={
                props.below &&
                ((id) => {
                  const photo = found.photos.find((one) => one.id === id);
                  return photo && props.below?.(photo);
                })
              }
              state={props.inHistory ? { before: answer?.before } : {}}
              photos={found.photos}
            />
          )}
          <ResultPages
            isFirst={!after}
            isKnown={!!before}
            isLast={!found.next}
            onNewer={() => {
              if (!busy) open(before?.at(-1) ?? "", before?.slice(0, -1) ?? []);
            }}
            onOlder={() => {
              if (!busy && found.next)
                open(found.next, before && [...before, after]);
            }}
          />
        </>
      )}
      {viewer.id !== undefined && (
        <PhotoViewer
          id={viewer.id}
          moment={viewer.moment}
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
