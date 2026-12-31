import { useState } from "react";
import { Link } from "react-router";
import type { MapPlaces, NoTown } from "../api";
import { text } from "../text/en";
import { countryName } from "./searchAddress";

/** The same photos as on the map, by country and town. For everyone, and without a mouse. */
export function PlacesList(props: {
  places: MapPlaces;
  /** What follows the question mark in the address, such as country=PL. */
  chosen: string;
  onChoose: (query: string) => void;
}) {
  const { countries, without_town, without_location } = props.places;
  // On small screens, it makes room for the photos.
  const [isOpen] = useState(
    () => !window.matchMedia("(max-width: 50rem), (max-height: 30rem)").matches,
  );
  const linkTo = (query: string, label: string) => (
    <Link
      to={`/location?${query}`}
      aria-current={props.chosen === query}
      onClick={() => {
        props.onChoose(query);
      }}
    >
      {label}
    </Link>
  );
  const noTown = (kind: NoTown, photos: number) =>
    photos > 0 && <li>{linkTo(`place=${kind}`, text.noTown[kind](photos))}</li>;
  return (
    <details className="places" open={isOpen}>
      <summary>{text.countriesAndTowns}</summary>
      <ul>
        {countries.map(({ code, photos, towns }) => {
          const country = countryName(code);
          return (
            <li key={code}>
              {linkTo(`country=${code}`, text.withPhotos(country, photos))}
              <details>
                <summary>{text.townsIn(country, towns.length)}</summary>
                <ul>
                  {towns.map((town) => (
                    <li key={town.id}>
                      {linkTo(
                        `town=${String(town.id)}`,
                        text.withPhotos(town.name, town.photos),
                      )}
                    </li>
                  ))}
                </ul>
              </details>
            </li>
          );
        })}
        {noTown("no_town", without_town)}
        {noTown("none", without_location)}
      </ul>
    </details>
  );
}
