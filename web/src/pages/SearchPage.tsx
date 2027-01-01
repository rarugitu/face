import { useId, useLayoutEffect, useMemo, useRef, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { findPhotos } from "../api";
import { FaceLink } from "../parts/FaceLink";
import { withoutMoment } from "../parts/movieTimes";
import { Page } from "../parts/Page";
import {
  change,
  isKind,
  kindsWanted,
  lastOf,
  peopleIn,
  peopleOutside,
  searchAddress,
} from "../parts/searchAddress";
import { SearchForm } from "../parts/SearchForm";
import { conditionsOf, SearchResults } from "../parts/SearchResults";
import { PhotoViewer } from "../parts/PhotoViewer";
import { useResultNeighbours } from "../parts/useResultNeighbours";
import { useSearch } from "../parts/useSearch";
import { useSearchChoices } from "../parts/useSearchChoices";
import { useViewer } from "../parts/useViewer";
import { text } from "../text";

/** Finds photos. The web address holds the whole search, so that it can be opened again. */
export function SearchPage(props: { onLoggedOut: () => void }) {
  const location = useLocation();
  const navigate = useNavigate();
  // How many photos a page has is not for the address to say. A moment is about the open movie.
  const params = new URLSearchParams(withoutMoment(location.search));
  params.delete("limit");
  const query = params.toString();
  // The browser keeps this with the page in its history. A shared address does not have it.
  const { before: kept } = (location.state ?? {}) as { before?: string[] };
  // Going back gives an equal list, but another one. That is no reason to search again.
  const pagesBefore = JSON.stringify(kept ?? null);
  const before = useMemo(
    () => (JSON.parse(pagesBefore) as string[] | null) ?? undefined,
    [pagesBefore],
  );

  const { answer, busy, again } = useSearch(
    query,
    before,
    props.onLoggedOut,
    findPhotos,
  );
  const viewer = useViewer("/search", "/search/photos");
  const neighbours = useResultNeighbours(
    answer,
    viewer.id,
    props.onLoggedOut,
    findPhotos,
  );
  const { choices, failed, load, people, nameOf } = useSearchChoices([
    ...new Set([...peopleIn(params), ...peopleOutside(params)]),
  ]);

  // On a small screen, the form makes room for the results after each search. The styles of
  // .search-form decide what is small. Elsewhere, the form is always there.
  const conditions = change(params, []).toString();
  // What was searched, such as only movies, begins the sentence.
  const searchedFor = conditionsOf(change(params, ["kind"]), nameOf, choices);
  const isNew = conditions === "";
  const [form, setForm] = useState({ conditions, open: isNew });
  // Another search was opened, for example with Back.
  if (form.conditions !== conditions) setForm({ conditions, open: isNew });
  const formId = useId();
  const openForm = useRef<HTMLButtonElement>(null);
  const hasSearched = useRef(false);
  useLayoutEffect(() => {
    const button = openForm.current;
    if (!hasSearched.current || !button) return;
    hasSearched.current = false;
    // Where the form is always there, this button is hidden and there is nothing to do.
    if (!button.offsetParent) return;
    // The button that was pressed has just disappeared.
    button.focus({ preventScroll: true });
    button.parentElement?.scrollIntoView();
  });

  return (
    <Page title={text.search}>
      <p>
        <Link to="/search/example">{text.searchWithPhoto}</Link>
      </p>
      {choices && (
        <div className={form.open ? "search-form" : "search-form closed"}>
          {!isNew && (
            <div className="summary">
              {(searchedFor.length > 0 || isKind(lastOf(params, "kind"))) && (
                <p>
                  {text.searchedFor(
                    searchedFor.map(({ label }) => label),
                    kindsWanted(params, choices),
                  )}
                </p>
              )}
              <button
                type="button"
                ref={openForm}
                aria-expanded={form.open}
                aria-controls={formId}
                onClick={() => {
                  setForm({ conditions, open: !form.open });
                }}
              >
                {text.changeSearch}
              </button>
            </div>
          )}
          <div id={formId}>
            <SearchForm
              query={conditions}
              choices={choices}
              people={people}
              busy={busy}
              onSearch={(next) => {
                // The same search again is not another step for Back.
                if (next.toString() === query) again();
                else void navigate(searchAddress(next));
                if (next.size === 0) return;
                setForm({ conditions, open: false });
                hasSearched.current = true;
              }}
            />
          </div>
        </div>
      )}
      {!choices && !failed && <p>{text.loading}</p>}
      {failed && !choices && answer?.outcome.kind !== "failed" && (
        <>
          <p className="problem" role="alert">
            {text.choicesProblem}
          </p>
          <button type="button" onClick={load}>
            {text.tryAgain}
          </button>
        </>
      )}
      <SearchResults
        answer={answer}
        busy={busy}
        nameOf={nameOf}
        choices={choices}
        addressOf={viewer.addressOf}
        onAgain={() => {
          again();
          if (!choices) load();
        }}
        onPage={(after, pagesBefore) => {
          const next = change(params, [], after ? { after } : {});
          void navigate(searchAddress(next), {
            state: pagesBefore && { before: pagesBefore },
          });
        }}
      />
      {viewer.id !== undefined && (
        <PhotoViewer
          id={viewer.id}
          moment={viewer.moment}
          wanted={peopleIn(params)}
          previous={neighbours.previous}
          next={neighbours.next}
          onMove={viewer.move}
          onClose={viewer.close}
          onLoggedOut={props.onLoggedOut}
          faceActions={(face, onChange) => (
            <FaceLink face={face} onChange={onChange} />
          )}
        />
      )}
    </Page>
  );
}
