import type { ReactNode } from "react";
import { Link, type To } from "react-router";
import { type ListedPhoto, type Moment, previewAddress } from "../api";
import { text } from "../text";
import { describeWithLength } from "./describePhoto";
import { clockTime, lengthInSeconds, withMoment } from "./movieTimes";
import { FROM_LIST, linkId } from "./useViewer";

/** A photo or movie. When the list is about a face, also when that face comes into view. */
type GridPhoto = ListedPhoto &
  Partial<Pick<Moment, "seen_from_ms"> & { face_id: number }>;

const addressInAll = (id: number, at: number | null, face?: number): To => ({
  pathname: `/photos/${String(id)}`,
  search: withMoment("", at, face),
});

/**
 * Photos and movies in rows. Each opens in the viewer. A list with a viewer of its own passes
 * `addressOf` from `useViewer`, and in `state` what its page keeps in the history of the browser.
 */
export function PhotoGrid(props: {
  photos: GridPhoto[];
  state?: object;
  /** `at` is the moment at which a movie opens, and `face` who is seen then. */
  addressOf?: (id: number, at: number | null, face?: number) => To;
  /** What to show below a photo. */
  below?: ((id: number) => ReactNode) | undefined;
}) {
  const { photos, state, addressOf = addressInAll } = props;
  return (
    <ul className="photo-grid">
      {photos.map((photo) => (
        <li key={photo.id}>
          <Link
            id={linkId(photo.id)}
            to={addressOf(photo.id, photo.seen_from_ms ?? null, photo.face_id)}
            state={{ ...state, ...FROM_LIST }}
          >
            <img
              src={previewAddress(photo.id)}
              alt={describeWithLength(photo)}
              loading="lazy"
            />
            {/* The space is for screen readers. */ " "}
            {photo.kind === "movie" && photo.length_ms !== null && (
              // The words are in the description of the picture.
              <span className="mark movie-mark" aria-hidden="true">
                <svg viewBox="0 0 16 16">
                  <path d="M3 1.5v13L14.5 8z" />
                </svg>
                {clockTime(lengthInSeconds(photo.length_ms) * 1000)}
              </span>
            )}
            {photo.copies > 0 && (
              <span
                className="mark copies-mark"
                title={text.moreCopies(photo.copies)}
              >
                {/* One sheet on top of another. */}
                <svg viewBox="0 0 16 16" aria-hidden="true">
                  <path d="M5 5h9v9H5zM11 5V2H2v9h3" />
                </svg>
                <span aria-hidden="true">{photo.copies}</span>
                <span className="only-read">
                  {text.moreCopies(photo.copies)}
                </span>
              </span>
            )}
          </Link>
          {props.below?.(photo.id)}
        </li>
      ))}
    </ul>
  );
}
