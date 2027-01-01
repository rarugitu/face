import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Link,
  NavigationType,
  useLocation,
  useNavigate,
  useNavigationType,
} from "react-router";
import {
  type CirclePage,
  findCirclePhotos,
  findPhotos,
  getMapPlaces,
  type MapPlaces,
  RequestFailed,
  type SearchPage,
} from "../api";
import { type CircleId, isSameCircle, MapView } from "../map/MapView";
import { isView, type View } from "../map/view";
import { FaceLink } from "../parts/FaceLink";
import { Page } from "../parts/Page";
import { PhotosOfPlace } from "../parts/PhotosOfPlace";
import { PhotoViewer } from "../parts/PhotoViewer";
import { PlacesList } from "../parts/PlacesList";
import { countryName, isCountry, lastOf } from "../parts/searchAddress";
import { useViewer } from "../parts/useViewer";
import { text } from "../text";
import { kindsOf } from "../text/kinds";

const QUIET = 400; // milliseconds. Safari refuses to write the history much more often.

/**
 * What the browser keeps with this page in its history, so that Back and reloading work. It is not
 * in the address: browsers show addresses to everyone who uses them, and send them to other devices
 * and to their makers. A part of the map can say where someone lives.
 */
interface Kept {
  view: View | undefined;
  circle: CircleId | undefined;
  /** Which page of the photos, and those before it. */
  after: string;
  before: string[] | undefined;
  /** Someone came from the place of a photo, to see the map. */
  fromPhoto: boolean;
}

function readKept(state: unknown): Kept {
  const { view, circle, after, before, fromPhoto } = (state ??
    {}) as Partial<Kept>;
  return {
    view: isView(view) ? view : undefined,
    circle,
    after: after ?? "",
    before,
    fromPhoto: fromPhoto === true,
  };
}

/** The place in the address: a country, a town, or the photos without one. */
function readPlace(search: string): string {
  const params = new URLSearchParams(search);
  for (const name of ["town", "country", "place"]) {
    const value = lastOf(params, name);
    if (value) return new URLSearchParams({ [name]: value }).toString();
  }
  return "";
}

/** The name of that place, and its part of the map. */
function describe(place: string, places: MapPlaces) {
  const [[kind, value] = ["", ""]] = new URLSearchParams(place);
  const { countries } = places;
  if (kind === "country")
    return {
      name: isCountry(value) ? countryName(value) : "",
      area: countries.find(({ code }) => code === value)?.area,
    };
  if (kind === "town")
    return countries
      .flatMap(({ towns }) => towns)
      .find(({ id }) => String(id) === value);
  return {
    name: "",
    area: value === "no_town" ? places.without_town_area : undefined,
  };
}

/** Going back gives an equal list, but another one. That is no reason to ask the server again. */
function useSameList(list: string[] | undefined) {
  const content = JSON.stringify(list ?? null);
  return useMemo(
    () => (JSON.parse(content) as string[] | null) ?? undefined,
    [content],
  );
}

/** A map with all photos that say where they were taken. */
export function LocationPage(props: { onLoggedOut: () => void }) {
  const { onLoggedOut } = props;
  const location = useLocation();
  const { pathname, search, key } = location;
  const navigate = useNavigate();
  const keptState = readKept(location.state);
  const { view: keptView, after } = keptState;
  const before = useSameList(keptState.before);
  const viewer = useViewer("/location", "/location/photos");

  const [places, setPlaces] = useState<MapPlaces | "problem">();
  const load = useCallback(() => {
    getMapPlaces().then(setPlaces, (error: unknown) => {
      if (error instanceof RequestFailed && error.status === 401) onLoggedOut();
      else setPlaces("problem");
    });
  }, [onLoggedOut]);
  useEffect(load, [load]);

  // Going back, or choosing another place, moves the map.
  const [map, setMap] = useState({ key, view: keptView });
  if (map.key !== key) setMap({ key, view: keptView });
  const { view } = map;
  const isKept = JSON.stringify(view) === JSON.stringify(keptView);
  useEffect(() => {
    if (isKept) return;
    const timer = setTimeout(() => {
      const state = { ...(location.state as object | null), view };
      void navigate({ pathname, search }, { replace: true, state });
    }, QUIET);
    return () => {
      clearTimeout(timer);
    };
  }, [isKept, view, location.state, pathname, search, navigate]);

  const place = readPlace(search);
  const circle = place ? undefined : keptState.circle;
  const hasPhotos = place !== "" || circle !== undefined;
  // The square that was asked for can be any of those in a circle. The answer says which circle.
  const [found, setFound] = useState<{ asked: CircleId; is: CircleId }>();
  const chosen =
    circle && found && isSameCircle(found.asked, circle) ? found.is : circle;

  // The photo can have been open on top of this page, which was then scrolled down to its photos.
  const isNew = useNavigationType() === NavigationType.Push;
  const showsMap = isNew && keptState.fromPhoto;
  useEffect(() => {
    if (showsMap) document.querySelector<HTMLElement>("main h1")?.focus();
  }, [showsMap, key]);

  const heading = useRef<HTMLDivElement>(null);
  const wasChosen = useRef(false); // by someone on this page, and not by its address
  function showPhotos() {
    if (!wasChosen.current || !heading.current) return;
    wasChosen.current = false;
    heading.current.focus({ preventScroll: true });
    heading.current.scrollIntoView({ block: "nearest" });
  }

  function choose(id: CircleId) {
    wasChosen.current = true;
    if (isSameCircle(chosen, id)) showPhotos();
    else void navigate("/location", { state: { view, circle: id } });
  }
  /** The link itself leads there. */
  function choosePlace(query: string) {
    wasChosen.current = true;
    // The same photos again bring no new answer to wait for.
    if (query === place && !after) showPhotos();
  }
  function openPage(after: string, before: string[] | undefined) {
    wasChosen.current = true;
    const state = { view, circle, after, before };
    void navigate({ pathname, search }, { state });
  }

  const known = places === "problem" ? undefined : places;
  const described = known && describe(place, known);
  const elsewhere = kindsOf(
    known?.without_location ?? 0,
    known?.movies_without_location,
  );
  const query = new URLSearchParams(
    circle
      ? Object.entries(circle).map(([name, value]) => [name, String(value)])
      : place,
  );
  if (after) query.set("after", after);
  // The photos stay until the next ones arrive, so their title is not always about `place`.
  function titleOf(page: CirclePage | SearchPage, query: string) {
    const { total, movies } = page;
    if ("town" in page) return text.photosNear(total, page.town, movies);
    const place = readPlace(query);
    if (place === "place=none") return text.noTown.none(total);
    if (place === "place=no_town") return text.noTown.no_town(total);
    const name = (known && describe(place, known)?.name) ?? "";
    if (place.startsWith("town") && name)
      return text.photosNear(total, name, movies);
    return text.photosIn(total, name, movies);
  }

  return (
    <Page title={text.location}>
      {places === "problem" && (
        <>
          <p className="problem" role="alert">
            {text.serverProblem}
          </p>
          <button type="button" onClick={load}>
            {text.tryAgain}
          </button>
        </>
      )}
      {!places && <p>{text.loading}</p>}
      {known?.photos === 0 && <p>{text.noPhotosOnMap(elsewhere)}</p>}
      {known && (
        <>
          <a
            className="skip"
            href="#places"
            onClick={(event) => {
              // Following it would be another step in the history, without the map as it is.
              event.preventDefault();
              document.getElementById("places")?.focus();
            }}
          >
            {text.skipMap}
          </a>
          <div className="location">
            <div>
              <MapView
                view={view}
                area={described?.area ?? known.area}
                all={known.area}
                most={known.countries[0]?.area}
                kinds={kindsOf(known.photos, known.movies)}
                chosen={chosen}
                onView={(next) => {
                  setMap({ key, view: next });
                }}
                onChoose={choose}
                onLoggedOut={onLoggedOut}
              />
              {known.photos > 0 && known.without_location > 0 && (
                <p>
                  {text.notOnMap(
                    known.without_location,
                    known.movies_without_location,
                  )}{" "}
                  <Link
                    to="/location?place=none"
                    onClick={() => {
                      choosePlace("place=none");
                    }}
                  >
                    {text.showNotOnMap(elsewhere)}
                  </Link>
                </p>
              )}
              <p className="hint">
                {text.outlinesFrom}{" "}
                <a href="https://www.naturalearthdata.com/" rel="noreferrer">
                  {text.naturalEarth}
                </a>
              </p>
            </div>
            <div id="places" tabIndex={-1}>
              <PlacesList
                places={known}
                chosen={place}
                onChoose={choosePlace}
              />
            </div>
            {hasPhotos && (
              <PhotosOfPlace<CirclePage | SearchPage>
                query={query.toString()}
                before={before}
                find={circle ? findCirclePhotos : findPhotos}
                titleOf={titleOf}
                viewer={viewer}
                state={{ view, circle, after }}
                heading={heading}
                onShown={(page) => {
                  if (circle && page && "row" in page) {
                    const { column, row } = page;
                    if (column !== null && row !== null)
                      setFound({
                        asked: circle,
                        is: { zoom: circle.zoom, column, row },
                      });
                  }
                  showPhotos();
                }}
                onPage={openPage}
                onLoggedOut={onLoggedOut}
              />
            )}
          </div>
        </>
      )}
      {/* The address of a photo, opened without a place. */}
      {viewer.id !== undefined && !(known && hasPhotos) && (
        <PhotoViewer
          id={viewer.id}
          moment={viewer.moment}
          previous={null}
          next={null}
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
