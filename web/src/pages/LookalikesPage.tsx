import { useCallback } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import {
  getLookalikes,
  type LookalikeGroup,
  type LookalikeState,
  previewAddress,
} from "../api";
import { Page } from "../parts/Page";
import { Pages } from "../parts/Pages";
import { lastOf } from "../parts/searchAddress";
import { useAnswer } from "../parts/useAnswer";
import { useRepeat } from "../parts/useRepeat";
import { language, text } from "../text";

const STATES: LookalikeState[] = ["open", "decided", "kept"];
const isState = (name: string): name is LookalikeState =>
  (STATES as string[]).includes(name);

/** The number of a page in an address. Anything else means the first one. */
export const pageIn = (params: URLSearchParams) => {
  const page = lastOf(params, "page");
  return /^[1-9]\d{0,6}$/.test(page) ? Number(page) : 1;
};

/** What follows the address of the page. The usual values are left out. */
function searchFor(show: LookalikeState, page = 1): string {
  const params = new URLSearchParams({
    ...(show !== "open" && { show }),
    ...(page > 1 && { page: String(page) }),
  });
  return params.size > 0 ? `?${params.toString()}` : "";
}

const dayOf = (takenAt: string | null) =>
  takenAt
    ? new Date(takenAt).toLocaleDateString(language, { dateStyle: "long" })
    : text.photoWithoutDate;

/** `list` is where the group leads back to. */
function Group(props: { group: LookalikeGroup; list: string }) {
  const { photo_id, files, photos, size, taken_at } = props.group;
  return (
    <li>
      <Link to={`/similar/${String(photo_id)}`} state={{ list: props.list }}>
        <span className="cover">
          {/* The words below say what it is. */}
          <img src={previewAddress(photo_id)} alt="" loading="lazy" />
          <span className="mark copies-mark" aria-hidden="true">
            <svg viewBox="0 0 16 16">
              <path d="M5 5h9v9H5zM11 5V2H2v9h3" />
            </svg>
            {files}
          </span>
        </span>
        {dayOf(taken_at)}{" "}
        <small>{text.lookalikes.filesIn(files, photos)}</small>{" "}
        <small>{text.size(size)}</small>
      </Link>
    </li>
  );
}

/** Groups of photos that look alike. The address says which ones, and which page of them. */
export function LookalikesPage(props: { onLoggedOut: () => void }) {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const wanted = lastOf(params, "show");
  const show = isState(wanted) ? wanted : "open";
  const page = pageIn(params);
  const ask = useCallback(() => getLookalikes(show, page), [show, page]);
  const { given, problem, look, isOld } = useAnswer(ask, props.onLoggedOut);
  // Groups that someone is looking at must not change places by themselves.
  const isWaiting = !!given && given.left > 0 && given.groups.length === 0;
  useRepeat(look, isWaiting);

  const turnTo = (next: number) => {
    void navigate({ search: searchFor(show, next) });
  };
  const nothingAtAll = !!given && given.open + given.decided + given.kept === 0;
  return (
    <Page title={text.lookalikes.title}>
      <p>{text.lookalikes.explanation}</p>
      {problem && (
        <>
          <p className="problem" role="alert">
            {text.serverProblem}
          </p>
          <button type="button" onClick={() => void look()}>
            {text.tryAgain}
          </button>
        </>
      )}
      {!given && !problem && <p role="status">{text.loading}</p>}
      {given && (
        <div className="lookalikes" aria-busy={isOld}>
          <nav className="choices" aria-label={text.lookalikes.whichGroups}>
            {STATES.map((state) => (
              <Link
                key={state}
                className="button"
                to={{ search: searchFor(state) }}
                aria-current={state === show ? "page" : undefined}
              >
                {text.lookalikes.show[state](given[state])}
              </Link>
            ))}
          </nav>
          <p>
            <Link to="/similar/report">
              {text.lookalikes.toReport(given.decided)}
            </Link>
          </p>
          {given.left > 0 && (
            <div className="still-comparing">
              <p>{text.lookalikes.left(given.left)}</p>
              {!isWaiting && (
                <button type="button" onClick={() => void look()}>
                  {text.updateList}
                </button>
              )}
            </div>
          )}
          {given.groups.length > 0 ? (
            <ul className="photo-grid">
              {given.groups.map((group) => (
                <Group
                  key={group.photo_id}
                  group={group}
                  list={searchFor(show, page)}
                />
              ))}
            </ul>
          ) : (
            !isOld && (
              <p>
                {page > 1
                  ? text.pageEmpty
                  : nothingAtAll
                    ? text.lookalikes.nothingFound
                    : text.lookalikes.nothing[show]}
              </p>
            )
          )}
          <Pages
            label={text.photoPages}
            number={page}
            total={Math.max(page, given.pages)}
            hasOlder={page < given.pages}
            newer={text.lookalikes.previousPage}
            older={text.lookalikes.nextPage}
            onNewer={() => {
              // Straight to the last one that there is.
              turnTo(Math.max(1, Math.min(page - 1, given.pages)));
            }}
            onOlder={() => {
              turnTo(page + 1);
            }}
          />
        </div>
      )}
    </Page>
  );
}
