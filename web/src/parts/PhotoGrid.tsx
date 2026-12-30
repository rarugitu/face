import { Link } from "react-router";
import { text } from "../text/en";

export interface GridPhoto {
  id: number;
  preview: string;
  /** What the camera's clock showed, such as 2023-07-01T12:30:05. */
  takenAt: string | null;
}

function describe(photo: GridPhoto): string {
  if (!photo.takenAt) return text.photoWithoutDate;
  const date = new Date(photo.takenAt);
  return text.photoFrom(date.toLocaleDateString("en", { dateStyle: "long" }));
}

/** Photos in rows. Each opens its own page. */
export function PhotoGrid(props: { photos: GridPhoto[] }) {
  return (
    <ul className="photo-grid">
      {props.photos.map((photo) => (
        <li key={photo.id}>
          <Link to={`/photos/${String(photo.id)}`}>
            <img src={photo.preview} alt={describe(photo)} loading="lazy" />
          </Link>
        </li>
      ))}
    </ul>
  );
}
