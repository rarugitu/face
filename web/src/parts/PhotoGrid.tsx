import type { ReactNode } from "react";
import { Link, type To } from "react-router";
import { text } from "../text/en";
import { describePhoto } from "./describePhoto";
import { FROM_LIST, linkId } from "./useViewer";

export interface GridPhoto {
  id: number;
  preview: string;
  /** What the camera's clock showed, such as 2023-07-01T12:30:05. */
  takenAt: string | null;
  /** How many other copies of the same picture are not in the grid. */
  copies: number;
}

/**
 * Photos in rows. Each opens in the viewer. A list with a viewer of its own passes `addressOf` from
 * `useViewer`, and in `state` what its page keeps in the history of the browser.
 */
export function PhotoGrid(props: {
  photos: GridPhoto[];
  state?: object;
  addressOf?: (id: number) => To;
  /** What to show below a photo. */
  below?: ((id: number) => ReactNode) | undefined;
}) {
  const { photos, state, addressOf = (id) => `/photos/${String(id)}` } = props;
  return (
    <ul className="photo-grid">
      {photos.map((photo) => (
        <li key={photo.id}>
          <Link
            id={linkId(photo.id)}
            to={addressOf(photo.id)}
            state={{ ...state, ...FROM_LIST }}
          >
            <img
              src={photo.preview}
              alt={describePhoto(photo.takenAt)}
              loading="lazy"
            />
            {/* The space is for screen readers. */ " "}
            {photo.copies > 0 && (
              <span
                className="copies-mark"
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
