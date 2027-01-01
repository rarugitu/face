import type { ReactNode } from "react";
import { Link } from "react-router";
import type { FaceDetails, PhotoDetails } from "../api";
import { lookAt } from "../map/view";
import { language, text } from "../text";
import { describeFolder } from "./describePhoto";
import { clockTime } from "./movieTimes";
import { PhotoCopies } from "./PhotoCopies";

function describeDate(takenAt: string | null): string {
  if (!takenAt) return text.withoutDate;
  return new Date(takenAt).toLocaleString(language, {
    dateStyle: "long",
    timeStyle: "short",
  });
}

function describePlace(photo: PhotoDetails): string {
  if (!photo.place) return photo.spot ? text.noTownNearby : text.noLocation;
  const { town, city, country } = photo.place;
  const countries = new Intl.DisplayNames(language, { type: "region" });
  return text.near([
    town,
    ...(city ? [city] : []),
    countries.of(country) ?? country,
  ]);
}

/**
 * What the map starts with, for the state of the browser's history. The address must not say where
 * a photo was taken. A hidden copy is in no circle.
 */
function mapFor(spot: { x: number; y: number }, shown: boolean) {
  const { view, circle } = lookAt(spot);
  return { view, circle: shown ? circle : undefined, fromPhoto: true };
}

/**
 * Where and when a photo was taken, its files, other copies of it, and who is in it. Who is in a
 * movie is in `MovieMoments`.
 */
export function PhotoFacts(props: {
  photo: PhotoDetails;
  faceActions?: (face: FaceDetails) => ReactNode;
  onOpen: (id: number) => void;
  onChange: () => void;
}) {
  const { photo, faceActions, onOpen, onChange } = props;
  return (
    <div className="facts">
      <h3>{text.photoDetails}</h3>
      <dl>
        <dt>{text.photoDate}</dt>
        <dd>{describeDate(photo.taken_at)}</dd>
        <dt>{text.place}</dt>
        <dd>
          {photo.spot ? (
            <Link
              to="/location"
              state={mapFor(photo.spot, photo.shown)}
              title={text.showOnMap}
            >
              {describePlace(photo)}
            </Link>
          ) : (
            describePlace(photo)
          )}
        </dd>
        <dt>{photo.files.length > 1 ? text.files : text.file}</dt>
        {photo.files.length === 0 && <dd>{text.noFile(photo.kind)}</dd>}
        {photo.files.map((file, index) => (
          // Files never change places while a photo is open, and two can have the same name.
          <dd key={index}>
            <span className="path">{file.name}</span>
            <small className="path">{describeFolder(file.folder)}</small>
            {file.missing && (
              <small className="problem">{text.fileMissing}</small>
            )}
          </dd>
        ))}
        {photo.length_ms !== null && (
          <>
            <dt>{text.movieLength}</dt>
            <dd>{clockTime(photo.length_ms)}</dd>
          </>
        )}
        <dt>{text.photoSize}</dt>
        <dd>{text.pixels(photo.width, photo.height)}</dd>
      </dl>
      <PhotoCopies
        key={photo.id}
        photo={photo}
        onOpen={onOpen}
        onChange={onChange}
      />
      {photo.kind === "photo" && <h3>{text.faces(photo.faces.length)}</h3>}
      {photo.kind === "photo" && photo.faces.length === 0 && (
        <p>{text.noFaces}</p>
      )}
      {photo.kind === "photo" && photo.faces.length > 0 && (
        <ul>
          {photo.faces.map((face, index) => (
            <li key={face.id}>
              <span className="path">
                {/* The same number as on its outline. */}
                {face.person?.name ?? text.unnamedFace(index + 1)}
              </span>
              {faceActions?.(face)}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
