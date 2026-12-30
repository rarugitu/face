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
 * Photos in rows. Each opens in the viewer, unless `linked` is false. A list with a viewer of its
 * own passes `addressOf` from `useViewer`.
 */
export function PhotoGrid(props: {
  photos: GridPhoto[];
  linked?: boolean;
  addressOf?: (id: number) => To;
}) {
  const {
    photos,
    linked = true,
    addressOf = (id) => `/photos/${String(id)}`,
  } = props;
  const picture = (photo: GridPhoto) => (
    <img
      src={photo.preview}
      alt={describePhoto(photo.takenAt)}
      loading="lazy"
    />
  );
  return (
    <ul className="photo-grid">
      {photos.map((photo) => (
        <li key={photo.id}>
          {linked ? (
            <Link
              id={linkId(photo.id)}
              to={addressOf(photo.id)}
              state={FROM_LIST}
            >
              {picture(photo)}
            </Link>
          ) : (
            picture(photo)
          )}
        </li>
      ))}
    </ul>
  );
}
