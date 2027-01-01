import { useId, useState } from "react";
import type { Person, SearchChoices } from "../api";
import { text } from "../text";
import { kindsOf } from "../text/kinds";
import { PeopleChoice } from "./PeopleChoice";
import {
  type Choice,
  countryName,
  dayName,
  isCountry,
  readChoice,
  writeChoice,
} from "./searchAddress";

const LAST_DAY = "9999-12-31"; // otherwise browsers accept years with six digits

function DateChoice(props: {
  choice: Choice;
  choices: SearchChoices;
  onChange: (change: Partial<Choice>) => void;
}) {
  const { choice, choices } = props;
  const { first_day, last_day } = choices;
  const id = useId();
  return (
    <fieldset>
      <legend>{text.dateTaken}</legend>
      <div className="side-by-side">
        {(["from", "to"] as const).map((end) => (
          <div className="field" key={end}>
            <label htmlFor={`${id}-${end}`}>
              {end === "from" ? text.firstDay : text.lastDay}
            </label>
            <input
              id={`${id}-${end}`}
              type="date"
              max={LAST_DAY}
              value={choice.noDate ? "" : choice[end]}
              disabled={choice.noDate}
              aria-describedby={first_day ? `${id}-hint` : undefined}
              onChange={(event) => {
                props.onChange({ [end]: event.target.value });
              }}
            />
          </div>
        ))}
      </div>
      {first_day && last_day && (
        <p id={`${id}-hint`}>
          {text.photoDates(
            dayName(first_day),
            dayName(last_day),
            kindsOf(choices.photos, choices.movies),
          )}
        </p>
      )}
      <label className="choice">
        <input
          type="checkbox"
          checked={choice.noDate}
          onChange={(event) => {
            props.onChange({ noDate: event.target.checked });
          }}
        />
        {text.noDate(choices.without_date)}
      </label>
    </fieldset>
  );
}

function PlaceChoice(props: {
  choice: Choice;
  choices: SearchChoices;
  onChange: (change: Partial<Choice>) => void;
}) {
  const { choice, choices } = props;
  const { place, town } = choice;
  const id = useId();
  const country = choices.countries.find(({ code }) => code === place);
  const towns = country?.towns ?? [];
  const isListed = towns.some((one) => String(one.id) === town);
  return (
    <fieldset>
      <legend>{text.placeTaken}</legend>
      <div className="side-by-side">
        <div className="field">
          <label htmlFor={`${id}-country`}>{text.country}</label>
          <select
            id={`${id}-country`}
            value={place}
            onChange={(event) => {
              props.onChange({ place: event.target.value, town: "" });
            }}
          >
            <option value="">{text.anyCountry}</option>
            {isCountry(place) && !country && (
              <option value={place}>
                {text.withPhotos(countryName(place), 0)}
              </option>
            )}
            {choices.countries.map(({ code, photos }) => (
              <option key={code} value={code}>
                {text.withPhotos(countryName(code), photos)}
              </option>
            ))}
            <option value="none">
              {text.noTown.none(choices.without_location)}
            </option>
            <option value="no_town">
              {text.noTown.no_town(choices.without_town)}
            </option>
          </select>
        </div>
        {(isCountry(place) || town) && (
          <div className="field">
            <label htmlFor={`${id}-town`}>{text.town}</label>
            <select
              id={`${id}-town`}
              value={town}
              onChange={(event) => {
                props.onChange({ town: event.target.value });
              }}
            >
              <option value="">{text.anyTown}</option>
              {town && !isListed && (
                <option value={town}>{text.townNotListed}</option>
              )}
              {towns.map((one) => (
                <option key={one.id} value={one.id}>
                  {text.withPhotos(one.name, one.photos)}
                </option>
              ))}
            </select>
          </div>
        )}
      </div>
    </fieldset>
  );
}

/** Without movies, there is nothing to choose. But an address can ask for them. */
function KindChoice(props: {
  choice: Choice;
  choices: SearchChoices;
  onChange: (change: Partial<Choice>) => void;
}) {
  const { kind } = props.choice;
  const name = useId();
  if (!props.choices.movies && !kind) return null;
  return (
    <fieldset>
      <legend>{text.photosOrMovies}</legend>
      <div className="side-by-side">
        {(["", "photo", "movie"] as const).map((one) => (
          <label className="choice" key={one}>
            <input
              type="radio"
              name={name}
              checked={kind === one}
              onChange={() => {
                props.onChange({ kind: one });
              }}
            />
            {text.showKinds[one]}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** Nothing is searched until the button is pressed, so that each search is one step for Back. */
export function SearchForm(props: {
  /** The search in the address, without its page. */
  query: string;
  choices: SearchChoices;
  people: Person[];
  busy: boolean;
  onSearch: (params: URLSearchParams) => void;
}) {
  const { query, choices, people } = props;
  const id = useId();
  const read = () => readChoice(new URLSearchParams(query), choices.countries);
  const [draft, setDraft] = useState(() => ({ query, choice: read() }));
  // Another search was opened, for example with Back.
  if (draft.query !== query) setDraft({ query, choice: read() });
  const { choice } = draft;
  const kinds = kindsOf(choices.photos, choices.movies);

  function update(change: Partial<Choice>) {
    setDraft((last) => ({ ...last, choice: { ...last.choice, ...change } }));
  }

  /** Nobody can be both in the photo and not in it. */
  function choose(side: "people" | "without", id: number, isChosen: boolean) {
    const other = side === "people" ? "without" : "people";
    const others = choice[side].filter((one) => one !== id);
    update({
      [side]: isChosen ? [...others, id] : others,
      ...(isChosen && { [other]: choice[other].filter((one) => one !== id) }),
    });
  }

  let hint = "";
  if (props.busy) hint = text.loading;
  else if (writeChoice(choice).toString() !== writeChoice(read()).toString())
    hint = text.notSearchedYet;

  return (
    <form
      role="search"
      className="search"
      onSubmit={(event) => {
        event.preventDefault();
        props.onSearch(writeChoice(choice));
      }}
    >
      <PeopleChoice
        label={text.peopleInPhoto(kinds)}
        hint={text.allOfThem}
        people={people}
        chosen={choice.people}
        startsOpen={query === ""}
        onChange={(id, isChosen) => {
          choose("people", id, isChosen);
        }}
      />
      <PeopleChoice
        label={text.peopleNotInPhoto(kinds)}
        hint={text.noneOfThem}
        people={people}
        chosen={choice.without}
        startsOpen={false}
        onChange={(id, isChosen) => {
          choose("without", id, isChosen);
        }}
      />
      <KindChoice choice={choice} choices={choices} onChange={update} />
      <DateChoice choice={choice} choices={choices} onChange={update} />
      <PlaceChoice choice={choice} choices={choices} onChange={update} />
      <div className="buttons">
        <button type="submit" className="main" aria-describedby={`${id}-hint`}>
          {text.searchButton}
        </button>
        <button
          type="button"
          onClick={() => {
            setDraft({
              query,
              choice: readChoice(new URLSearchParams(), []),
            });
            props.onSearch(new URLSearchParams());
          }}
        >
          {text.newSearch}
        </button>
      </div>
      <p id={`${id}-hint`} className="hint">
        {hint}
      </p>
    </form>
  );
}
