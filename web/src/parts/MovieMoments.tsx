import type { ReactNode } from "react";
import type { FaceDetails } from "../api";
import { text } from "../text";
import { FacePicture } from "./FacePicture";
import { type PersonInMovie, timesOf } from "./moments";
import { PlayIcon } from "./PlayIcon";

export const nameInMovie = ({ name, number }: PersonInMovie) =>
  name ?? text.unnamedFace(number);

/** Who is in a movie, and when. Each moment can be played, or looked at as a picture. */
export function MovieMoments(props: {
  people: PersonInMovie[];
  /** The one that was chosen last. */
  chosen: FaceDetails | undefined;
  /** False while the movie is playing. */
  showsPicture: boolean;
  /** False when there are only pictures, because the movie cannot be played. */
  canPlay: boolean;
  onPlay: (face: FaceDetails) => void;
  /** Shows the picture of a moment. Null shows none. */
  onPicture: (face: FaceDetails | null) => void;
  faceActions: (face: FaceDetails) => ReactNode;
}) {
  const { people, chosen, canPlay } = props;
  return (
    <div className="moments">
      <h3>{text.inMovie}</h3>
      {people.length === 0 && <p>{text.noFacesInMovie}</p>}
      <ul>
        {people.map((person) => (
          <li key={person.moments[0]?.id}>
            <div className="who">
              <FacePicture face={person.moments[0]?.id ?? null} alt="" />
              <h4 className="path">{nameInMovie(person)}</h4>
              {person.isWanted && <small>{text.inYourSearch}</small>}
            </div>
            <ul>
              {person.moments.map((face) => {
                const isChosen = face.id === chosen?.id;
                const isShown = isChosen && props.showsPicture;
                const times = timesOf(face);
                const name = nameInMovie(person);
                return (
                  <li key={face.id} className={isChosen ? "chosen" : undefined}>
                    {canPlay && (
                      <button
                        type="button"
                        aria-label={text.playMoment(name, times)}
                        onClick={() => {
                          props.onPlay(face);
                        }}
                      >
                        <PlayIcon />
                        {times}
                      </button>
                    )}
                    <button
                      type="button"
                      aria-label={text.pictureOfMoment(name, times)}
                      aria-pressed={isShown}
                      onClick={() => {
                        props.onPicture(isShown ? null : face);
                      }}
                    >
                      {canPlay ? text.picture : times}
                    </button>
                    {isChosen && props.faceActions(face)}
                  </li>
                );
              })}
            </ul>
          </li>
        ))}
      </ul>
    </div>
  );
}
