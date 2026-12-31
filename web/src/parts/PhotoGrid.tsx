import type { ReactNode } from "react";
import { Link, type To } from "react-router";
import { describePhoto } from "./describePhoto";
import { FROM_LIST, linkId } from "./useViewer";

export interface GridPhoto {
  id: number;
  preview: string;
  /** What the camera's clock showed, such as 2023-07-01T12:30:05. */
  takenAt: string | null;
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
          </Link>
          {props.below?.(photo.id)}
        </li>
      ))}
    </ul>
  );
}
