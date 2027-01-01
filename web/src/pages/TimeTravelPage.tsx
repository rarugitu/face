import { useEffect, useMemo, useRef, useState } from "react";
import {
  Link,
  type To,
  useLocation,
  useNavigate,
  useParams,
} from "react-router";
import {
  findPhotos,
  getPerson,
  type ListedPhoto,
  type Person,
  RequestFailed,
} from "../api";
import { FaceLink } from "../parts/FaceLink";
import { withoutMoment } from "../parts/movieTimes";
import { Page } from "../parts/Page";
import { PhotoGrid } from "../parts/PhotoGrid";
import { PhotoViewer } from "../parts/PhotoViewer";
import { PHOTOS_ON_A_PAGE, ResultPages } from "../parts/ResultPages";
import { dayName } from "../parts/searchAddress";
import { useResultNeighbours } from "../parts/useResultNeighbours";
import { useSearch } from "../parts/useSearch";
import { useViewer } from "../parts/useViewer";
import { text } from "../text";
import { NotFoundPage } from "./NotFoundPage";

type TimeOrder = "newest" | "oldest";

const isDay = (day: string) => /^\d{4}-\d{2}-\d{2}$/.test(day);

/** The year the camera's clock showed, or empty when the photo has no date. */
const yearOf = (photo: ListedPhoto) => photo.taken_at?.slice(0, 4) ?? "";

function yearsOf(photos: ListedPhoto[]) {
  const groups: { year: string; photos: ListedPhoto[] }[] = [];
  for (const photo of photos) {
    const year = yearOf(photo);
    const last = groups.at(-1);
    if (last?.year === year) last.photos.push(photo);
    else groups.push({ year, photos: [photo] });
  }
  return groups;
}

/** Photos and movies of one person, from the newest to the oldest, or the other way. */
export function TimeTravelPage(props: { onLoggedOut: () => void }) {
  const { id = "" } = useParams();
  if (!/^[1-9]\d{0,14}$/.test(id)) return <NotFoundPage />;
  return (
    <OneJourney key={id} id={Number(id)} onLoggedOut={props.onLoggedOut} />
  );
}

function OneJourney(props: { id: number; onLoggedOut: () => void }) {
  const { id, onLoggedOut } = props;
  const list = `/people/${String(id)}/time`;
  const location = useLocation();
  const navigate = useNavigate();
  const page = new URLSearchParams(withoutMoment(location.search));
  const order: TimeOrder = page.get("order") === "oldest" ? "oldest" : "newest";
  const after = page.getAll("after").at(-1) ?? "";
  const query = searchOf(id, order, after);

  const { before: kept } = (location.state ?? {}) as { before?: string[] };
  const pagesBefore = JSON.stringify(kept ?? null);
  const before = useMemo(
    () => (JSON.parse(pagesBefore) as string[] | null) ?? undefined,
    [pagesBefore],
  );
  const { answer, busy, again } = useSearch(
    query,
    before,
    onLoggedOut,
    findPhotos,
  );
  const viewer = useViewer(list, `${list}/photos`);
  const neighbours = useResultNeighbours(
    answer,
    viewer.id,
    onLoggedOut,
    findPhotos,
  );
  const [person, setPerson] = useState<Person | "gone">();
  const newestLook = useRef(0);

  useEffect(() => {
    const number = ++newestLook.current;
    getPerson(id).then(
      (found) => {
        if (number === newestLook.current) setPerson(found);
      },
      (error: unknown) => {
        if (number !== newestLook.current) return;
        if (error instanceof RequestFailed && error.status === 401)
          onLoggedOut();
        else if (error instanceof RequestFailed && error.status === 404)
          setPerson("gone");
      },
    );
  }, [id, onLoggedOut]);

  const refused =
    answer?.outcome.kind === "refused" ? answer.outcome.refusal : undefined;
  const gone = person === "gone" || refused?.problem === "unknown_people";
  if (gone)
    return (
      <Page title={text.personGone}>
        <p>{text.personGoneExplanation}</p>
        <Link to="/people">{text.toPeople}</Link>
      </Page>
    );

  const name = person?.name;
  const title = name ? text.timeTravelOf(name) : text.timeTravel;
  const found =
    answer?.outcome.kind === "found" ? answer.outcome.page : undefined;
  const failed = answer?.outcome.kind === "failed" || refused !== undefined;

  function address(next: TimeOrder, keepPage: boolean) {
    const params = new URLSearchParams();
    if (next === "oldest") params.set("order", "oldest");
    if (keepPage && after) params.set("after", after);
    const search = params.toString();
    return { pathname: list, search: search ? `?${search}` : "" };
  }

  return (
    <Page title={title}>
      <p>
        <Link to={`/people/${String(id)}`}>{text.backToPerson}</Link>
      </p>
      <p>
        {order === "oldest" ? text.timeTravelOldest : text.timeTravelNewest}
      </p>
      <nav className="time-order" aria-label={text.timeOrder}>
        <Link
          className={order === "newest" ? "button main" : "button"}
          to={address("newest", order === "newest")}
          aria-current={order === "newest" ? "page" : undefined}
        >
          {text.newestFirst}
        </Link>
        <Link
          className={order === "oldest" ? "button main" : "button"}
          to={address("oldest", order === "oldest")}
          aria-current={order === "oldest" ? "page" : undefined}
        >
          {text.oldestFirst}
        </Link>
      </nav>
      <Gallery
        answer={answer}
        busy={busy}
        order={order}
        after={after}
        before={before}
        addressOf={viewer.addressOf}
        onPage={(nextAfter, pagesBefore) => {
          const params = new URLSearchParams();
          if (order === "oldest") params.set("order", "oldest");
          if (nextAfter) params.set("after", nextAfter);
          const search = params.toString();
          void navigate(
            { pathname: list, search: search ? `?${search}` : "" },
            { state: pagesBefore && { before: pagesBefore } },
          );
        }}
      />
      {failed && found === undefined && (
        <>
          <p className="problem" role="alert">
            {text.serverProblem}
          </p>
          <button type="button" onClick={again}>
            {text.tryAgain}
          </button>
        </>
      )}
      {viewer.id !== undefined && (
        <PhotoViewer
          id={viewer.id}
          moment={viewer.moment}
          wanted={[id]}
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
    </Page>
  );
}

function searchOf(id: number, order: TimeOrder, after: string) {
  const params = new URLSearchParams({ with: String(id) });
  if (order === "oldest") params.set("order", "oldest");
  if (after) params.set("after", after);
  return params.toString();
}

function Gallery(props: {
  answer: ReturnType<typeof useSearch>["answer"];
  busy: boolean;
  order: TimeOrder;
  after: string;
  before: string[] | undefined;
  addressOf: (id: number, at: number | null, face?: number) => To;
  onPage: (after: string, before: string[] | undefined) => void;
}) {
  const { answer, busy, order, after, before } = props;
  const status = useRef<HTMLDivElement>(null);
  const turn = answer?.turn ?? 0;
  useEffect(() => {
    if (turn > 1 && document.activeElement === document.body)
      status.current?.focus({ preventScroll: true });
  }, [turn]);

  const found =
    answer?.outcome.kind === "found" ? answer.outcome.page : undefined;
  if (!found) return busy ? <p>{text.loading}</p> : null;

  const pages = Math.ceil(found.total / PHOTOS_ON_A_PAGE);
  const place =
    found.photos.length === 0
      ? text.pageEmpty
      : before && pages > 1
        ? text.photoPage(before.length + 1, Math.max(pages, before.length + 1))
        : "";
  const oldest = order === "oldest";

  return (
    <section className="results" aria-busy={busy}>
      <div role="status" tabIndex={-1} ref={status}>
        <p>
          {found.total === 0
            ? text.noPhotosInTime
            : text.photosFound(found.total, found.movies)}
        </p>
        {place && <p>{place}</p>}
      </div>
      {found.total > 0 && (
        <div className="time-years">
          {yearsOf(found.photos).map((group) => (
            <section
              key={`${group.year || "none"}-${String(group.photos[0]?.id)}`}
            >
              <h2>{group.year || text.withoutDate}</h2>
              <PhotoGrid
                photos={group.photos}
                addressOf={props.addressOf}
                state={{ before }}
                below={(photoId) => {
                  const photo = group.photos.find((one) => one.id === photoId);
                  const day = photo?.taken_at?.slice(0, 10) ?? "";
                  return (
                    <span className="time-when">
                      {isDay(day) ? dayName(day) : text.withoutDate}
                    </span>
                  );
                }}
              />
            </section>
          ))}
        </div>
      )}
      <ResultPages
        isFirst={!after}
        isKnown={!!before}
        isLast={!found.next}
        back={oldest ? text.olderPhotos : undefined}
        forward={oldest ? text.newerPhotos : undefined}
        onNewer={() => {
          if (!busy)
            props.onPage(before?.at(-1) ?? "", before?.slice(0, -1) ?? []);
        }}
        onOlder={() => {
          if (!busy && found.next)
            props.onPage(found.next, before && [...before, after]);
        }}
      />
    </section>
  );
}
