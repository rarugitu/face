import { useLocation, useNavigate } from "react-router";
import { Page } from "../parts/Page";
import {
  change,
  peopleIn,
  peopleOutside,
  searchAddress,
} from "../parts/searchAddress";
import { SearchForm } from "../parts/SearchForm";
import { SearchResults } from "../parts/SearchResults";
import { useSearch } from "../parts/useSearch";
import { useSearchChoices } from "../parts/useSearchChoices";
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
  const { before } = (location.state ?? {}) as { before?: string[] };

  const { answer, busy, again } = useSearch(query, before, props.onLoggedOut);
  const { choices, failed, load, people, nameOf } = useSearchChoices([
    ...new Set([...peopleIn(params), ...peopleOutside(params)]),
  ]);

  return (
    <Page title={text.search}>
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
    </Page>
  );
}
