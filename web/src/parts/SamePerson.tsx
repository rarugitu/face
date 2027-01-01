import type { KeyboardEvent } from "react";
import type { Person } from "../api";
import { text } from "../text";
import { Dialog } from "./Dialog";
import { FacePicture } from "./FacePicture";

export interface SamePersonQuestion {
  title: string;
  explanation: string;
  /** The face that the question is about. */
  face: number | null;
  /** Who it could be. */
  people: Person[];
  onSame: (person: Person) => void;
  /** For someone else with the same name. */
  other?: { button: string; onChoose: () => void };
}

/** The Enter that opened the dialog must not also answer it while someone still holds the key. */
function ignoreHeldKey(event: KeyboardEvent) {
  if (event.repeat) event.preventDefault();
}

/** Asks whether two people are the same, with their pictures next to each other. */
export function SamePerson(props: {
  question: SamePersonQuestion;
  onClose: () => void;
}) {
  const { face, people, other, ...question } = props.question;
  return (
    <Dialog title={question.title} onClose={props.onClose}>
      <p>{question.explanation}</p>
      <div className="same-person">
        <div>
          <FacePicture face={face} alt={text.askedFace} />
        </div>
        {people.map((person) => {
          const photos = text.photoCount(person.photos, person.movies);
          return (
            <div key={person.id}>
              <FacePicture
                face={person.face_id}
                alt={text.faceOf(person.name ?? "")}
              />
              <span>
                {[person.name, photos, person.hidden && text.isHidden]
                  .filter(Boolean)
                  .join(", ")}
              </span>
              <button
                type="button"
                className="main"
                onKeyDown={ignoreHeldKey}
                onClick={() => {
                  props.onClose();
                  question.onSame(person);
                }}
              >
                {people.length === 1
                  ? text.samePerson
                  : text.samePersonWith(photos)}
              </button>
            </div>
          );
        })}
      </div>
      <div className="buttons">
        {other && (
          <button
            type="button"
            onKeyDown={ignoreHeldKey}
            onClick={() => {
              props.onClose();
              other.onChoose();
            }}
          >
            {other.button}
          </button>
        )}
        <button type="button" onClick={props.onClose}>
          {text.cancel}
        </button>
      </div>
    </Dialog>
  );
}
