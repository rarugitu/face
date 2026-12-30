import { useEffect, useRef } from "react";
import { Link, type To } from "react-router";
import { previewAddress, type SearchChoices, type SearchPage } from "../api";
import { text } from "../text/en";
import { PhotoGrid } from "./PhotoGrid";
import {
  change,
  countryName,
  dayName,
  isCountry,
  isNoTown,
  lastOf,
  peopleIn,
  peopleOutside,
  removeValues,
  searchAddress,
} from "./searchAddress";
import { type Answer, type Refusal, useCounts } from "./useSearch";

const PHOTOS_ON_A_PAGE = 60; // what the server gives
const MOST_ADVICE = 8; // each one is a search of its own

type NameOf = (person: number) => string;

/** Another search that someone can open. */
interface Way {
  label: string;
  params: URLSearchParams;
}

function Ways(props: { ways: Way[] }) {
  return (
    <ul>
      {props.ways.map(({ label, params }) => (
        <li key={params.toString()}>
          <Link to={searchAddress(params)}>{label}</Link>
        </li>
      ))}
      <li>
        <Link to="/search">{text.newSearch}</Link>
      </li>
    </ul>
  );
}

const isDay = (day: string) => !Number.isNaN(Date.parse(`${day}T00:00:00`));

/** Every condition of a search, with the search that is left without it. */
function conditionsOf(
  params: URLSearchParams,
  nameOf: NameOf,
  choices: SearchChoices | undefined,
): Way[] {
  const without = (name: string, person: number) =>
    removeValues(params, name, (value) => Number(value) === person);
  const ways = [
    ...peopleIn(params).map((person) => ({
      label: text.conditions.with(nameOf(person)),
      params: without("with", person),
    })),
    ...peopleOutside(params).map((person) => ({
      label: text.conditions.without(nameOf(person)),
      params: without("without", person),
    })),
  ];

  const from = lastOf(params, "from");
  const to = lastOf(params, "to");
  let days = "";
  if (isDay(from) && isDay(to))
    days = text.conditions.days(dayName(from), dayName(to));
  else if (isDay(from)) days = text.conditions.from(dayName(from));
  else if (isDay(to)) days = text.conditions.to(dayName(to));
  if (days) ways.push({ label: days, params: change(params, ["from", "to"]) });
  if (params.has("date"))
    ways.push({
      label: text.conditions.noDate,
      params: change(params, ["date"]),
    });

  const town = lastOf(params, "town");
  const country = lastOf(params, "country");
  const noTown = lastOf(params, "place");
  if (town)
    ways.push({
      label: text.conditions.place(townName(town, choices) ?? text.thisTown),
      params: change(params, ["town"]),
    });
  if (isCountry(country))
    ways.push({
      label: text.conditions.place(countryName(country)),
      params: change(params, ["country", "town"]),
    });
  if (isNoTown(noTown))
    ways.push({
      label: text.conditions.noTown[noTown],
      params: change(params, ["place"]),
    });
  return ways;
}

const townName = (town: string, choices: SearchChoices | undefined) =>
  choices?.countries
    .flatMap(({ towns }) => towns)
    .find(({ id }) => String(id) === town)?.name;

/** Says which condition to remove, and what that would find. */
function NothingFound(props: {
  params: URLSearchParams;
  nameOf: NameOf;
  choices: SearchChoices | undefined;
}) {
  const { params, choices } = props;
  const all = conditionsOf(params, props.nameOf, choices);
  const conditions = all.slice(0, MOST_ADVICE);
  const counts = useCounts(conditions.map((one) => one.params.toString()));
  const countOf = (way: Way) => counts[way.params.toString()];
  const town = lastOf(params, "town");
  const isHopeless =
    all.length > 1 && all.every((condition) => countOf(condition) === 0);

  if (all.length === 0) return <Link to="/">{text.toPhotos}</Link>;
  return (
    <>
      {town && choices && !townName(town, choices) && (
        <p>{text.townHasNoPhotos}</p>
      )}
      <p>{isHopeless ? text.removeSeveral : text.removeOne}</p>
      <Ways
        ways={conditions.map((condition) => ({
          ...condition,
          label: text.removeCondition(condition.label, countOf(condition)),
        }))}
      />
    </>
  );
}

/** What is wrong with a search that the server refused, and what to do about it. */
function explain(
  refusal: Refusal,
  params: URLSearchParams,
  nameOf: NameOf,
): { message: string; ways: Way[] } {
  const { people, parts } = refusal;
  const drop = (from: URLSearchParams, name: string) =>
    removeValues(from, name, (value) => people.includes(Number(value)));
  switch (refusal.problem) {
    case "unknown_people":
      return {
        message: text.peopleGone(people.length),
        ways: [
          {
            label: text.searchWithoutThem,
            params: drop(drop(params, "with"), "without"),
          },
        ],
      };
    case "unknown_town":
      return {
        message: text.townGone,
        ways: [
          { label: text.searchWithoutTown, params: change(params, ["town"]) },
        ],
      };
    case "with_and_without": {
      const names = people.map(nameOf);
      return {
        message: text.withAndWithout(names),
        ways: [
          { label: text.onlyWith(names), params: drop(params, "without") },
          { label: text.onlyWithout(names), params: drop(params, "with") },
        ],
      };
    }
    case "dates_reversed": {
      const days = { from: lastOf(params, "to"), to: lastOf(params, "from") };
      return {
        message: text.datesReversed,
        ways: [{ label: text.swapDates, params: change(params, [], days) }],
      };
    }
    case "date_and_no_date":
      return {
        message: text.dateAndNoDate,
        ways: [
          { label: text.onlyDates, params: change(params, ["date"]) },
          { label: text.onlyNoDate, params: change(params, ["from", "to"]) },
        ],
      };
    case "place_and_no_place":
      return {
        message: text.placeAndNoPlace,
        ways: [
          { label: text.onlyPlace, params: change(params, ["place"]) },
          {
            label: text.onlyNoPlace,
            params: change(params, ["country", "town"]),
          },
        ],
      };
    case "wrong_page":
      return {
        message: text.wrongPage,
        ways: [{ label: text.firstPage, params: change(params, []) }],
      };
  }
  if (parts.some((part) => part.tooLong))
    return { message: text.tooManyPeople, ways: [] };
  const names = [...new Set(parts.map((part) => part.name))];
  const rest = names.reduce((left, name) => {
    const wrong = parts.filter((part) => part.name === name);
    return removeValues(left, name, (_, index) =>
      wrong.some((part) => (part.index ?? index) === index),
    );
  }, params);
  return {
    message: text.notUnderstood(names),
    ways: [{ label: text.searchWithoutPart, params: rest }],
  };
}

/** Photos that may fit, but that a range of days or a place cannot judge. */
function LeftOut(props: {
  params: URLSearchParams;
  leftOut: SearchPage["left_out"];
}) {
  if (props.leftOut.length === 0) return null;
  return (
    <ul>
      {props.leftOut.map((lack) => {
        const { date, place, photos } = lack;
        const instead = change(
          props.params,
          [
            ...(date ? ["from", "to"] : []),
            ...(place ? ["country", "town"] : []),
          ],
          { ...(date && { date }), ...(place && { place }) },
        );
        return (
          <li key={`${String(date)} ${String(place)}`}>
            {text.leftOut(photos, lack)}{" "}
            <Link to={searchAddress(instead)}>{text.showLeftOut(lack)}</Link>
          </li>
        );
      })}
    </ul>
  );
}

function Pages(props: {
  isFirst: boolean;
  /** Without knowing the page before this one, there is only a way to the first. */
  isKnown: boolean;
  isLast: boolean;
  onNewer: () => void;
  onOlder: () => void;
}) {
  const { isFirst, isLast } = props;
  if (isFirst && isLast) return null;
  return (
    <nav className="pages" aria-label={text.photoPages}>
      {/* Never disabled for real, because that would take the keyboard away from them. */}
      <button
        type="button"
        aria-disabled={isFirst}
        onClick={() => {
          if (!isFirst) props.onNewer();
        }}
      >
        {props.isKnown ? text.newerPhotos : text.firstPage}
      </button>
      <button
        type="button"
        aria-disabled={isLast}
        onClick={() => {
          if (!isLast) props.onOlder();
        }}
      >
        {text.olderPhotos}
      </button>
    </nav>
  );
}

/** The newest answer. It stays until the next one arrives, so that the page does not jump. */
export function SearchResults(props: {
  answer: Answer | undefined;
  busy: boolean;
  nameOf: NameOf;
  choices: SearchChoices | undefined;
  addressOf: (photo: number) => To;
  onAgain: () => void;
  /** `after` of the page to open, and of all pages before that one if they are known. */
  onPage: (after: string, before: string[] | undefined) => void;
}) {
  const { answer, busy, nameOf, choices } = props;
  const status = useRef<HTMLDivElement>(null);
  const turn = answer?.turn ?? 0;
  useEffect(() => {
    // The focus was on a link that has just disappeared.
    if (turn > 1 && document.activeElement === document.body)
      status.current?.focus({ preventScroll: true });
  }, [turn]);

  const params = new URLSearchParams(answer?.query);
  const after = lastOf(params, "after");
  const before = after ? answer?.before : [];
  const outcome = answer?.outcome;
  const found = outcome?.kind === "found" ? outcome.page : undefined;
  const refused =
    outcome?.kind === "refused"
      ? explain(outcome.refusal, params, nameOf)
      : undefined;
  const isEmpty = found?.total === 0;
  const hasConditions = change(params, []).size > 0;

  let headline = refused?.message ?? "";
  let place = "";
  if (isEmpty) headline = hasConditions ? text.nothingFound : text.libraryEmpty;
  else if (found) {
    headline = text.photosFound(found.total);
    const pages = Math.ceil(found.total / PHOTOS_ON_A_PAGE);
    if (found.photos.length === 0) place = text.pageEmpty;
    else if (before && pages > 1)
      place = text.photoPage(
        before.length + 1,
        Math.max(pages, before.length + 1),
      );
  }

  return (
    <section className="results" aria-busy={busy}>
      {/* Always present, and read aloud once for each answer. */}
      <div role="status" tabIndex={-1} ref={status}>
        {headline && (
          <div key={turn}>
            <h2>{headline}</h2>
            {place && <p>{place}</p>}
          </div>
        )}
      </div>
      {outcome?.kind === "failed" && (
        <>
          <p className="problem" role="alert">
            {text.serverProblem}
          </p>
          <button type="button" onClick={props.onAgain}>
            {text.tryAgain}
          </button>
        </>
      )}
      {refused && <Ways ways={refused.ways} />}
      {isEmpty && (
        <NothingFound
          key={turn}
          params={params}
          nameOf={nameOf}
          choices={choices}
        />
      )}
      {found && <LeftOut params={params} leftOut={found.left_out} />}
      {found && !isEmpty && (
        <>
          <PhotoGrid
            addressOf={props.addressOf}
            state={{ before: answer?.before }}
            photos={found.photos.map((photo) => ({
              id: photo.id,
              preview: previewAddress(photo.id),
              takenAt: photo.taken_at,
            }))}
          />
          <Pages
            isFirst={!after}
            isKnown={!!before}
            isLast={!found.next}
            onNewer={() => {
              if (!busy)
                props.onPage(before?.at(-1) ?? "", before?.slice(0, -1) ?? []);
            }}
            onOlder={() => {
              if (!busy && found.next)
                props.onPage(found.next, before && [...before, after]);
            }}
          />
        </>
      )}
    </section>
  );
}
