import { useMemo } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { findPhotos } from "../api";
import { FaceLink } from "../parts/FaceLink";
import { Page } from "../parts/Page";
import {
  change,
  peopleIn,
  peopleOutside,
  searchAddress,
} from "../parts/searchAddress";
import { SearchForm } from "../parts/SearchForm";
import { SearchResults } from "../parts/SearchResults";
import { PhotoViewer } from "../parts/PhotoViewer";
import { useResultNeighbours } from "../parts/useResultNeighbours";
import { useSearch } from "../parts/useSearch";
import { useSearchChoices } from "../parts/useSearchChoices";
import { useViewer } from "../parts/useViewer";
import { text } from "../text/en";

/** Finds photos. The web address holds the whole search, so that it can be opened again. */
export function SearchPage(props: { onLoggedOut: () => void }) {
  const location = useLocation();
  const navigate = useNavigate();
  // How many photos a page has is not for the address to say.
  const params = new URLSearchParams(location.search);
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

  return (
    <Page title={text.search}>
      <p>
        <Link to="/search/example">{text.searchWithPhoto}</Link>
      </p>
      {choices && (
        <SearchForm
          query={change(params, []).toString()}
          choices={choices}
          people={people}
          busy={busy}
          onSearch={(next) => {
            // The same search again is not another step for Back.
            if (next.toString() === query) again();
            else void navigate(searchAddress(next));
          }}
        />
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
          previous={neighbours.previous}
          next={neighbours.next}
          onMove={viewer.move}
          onClose={viewer.close}
          onLoggedOut={props.onLoggedOut}
          faceActions={(face) => <FaceLink face={face} />}
        />
      )}
    </Page>
  );
}
