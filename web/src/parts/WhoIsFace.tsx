import { useCallback, useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import {
  getFace,
  getPeople,
  type OneFace,
  type Person,
  RequestFailed,
} from "../api";
import { text } from "../text/en";
import { FacePicture } from "./FacePicture";
import { useMayChange } from "./mayChange";
import { NameForm } from "./NameForm";
import { useChange } from "./useChange";
import { useGiveFaces } from "./useGiveFaces";
import { useMessage, useUndone } from "./useMessage";

/** A face with who it is, and a way to say so, also for other faces of the same person. */
export function WhoIsFace(props: {
  id: number;
  /** More faces that show the same person. */
  others: number[];
  onSaved: () => void;
  onLoggedOut: () => void;
}) {
  const { id, others, onLoggedOut } = props;
  const [face, setFace] = useState<OneFace>();
  const [people, setPeople] = useState<Person[]>([]);
  const newestLook = useRef(0);
  const showMessage = useMessage();
  const mayChange = useMayChange();
  const undone = useUndone();

  const look = useCallback(async () => {
    const number = ++newestLook.current;
    try {
      const [nextFace, named] = await Promise.all([
        getFace(id),
        getPeople("named"),
      ]);
      if (number !== newestLook.current) return; // a later look knows better
      setFace(nextFace);
      setPeople(named.people);
    } catch (error) {
      if (!(error instanceof RequestFailed)) throw error;
      if (number !== newestLook.current) return;
      if (error.status === 401) onLoggedOut();
      // The search below says what is wrong.
      else setFace(undefined);
    }
  }, [id, onLoggedOut]);
  useEffect(() => {
    void Promise.resolve().then(look);
  }, [look, undone]);

  const { busy, change } = useChange(onLoggedOut, look);
  const { giveTo, giveToName, question } = useGiveFaces(
    change,
    ({ name, answers }, faces) => {
      showMessage(text.facesMoved(faces.length, name ?? ""), answers);
      props.onSaved();
    },
  );

  const all = [id, ...others.filter((other) => other !== id)];
  const person = face?.person;
  const name = person?.name;
  const isSettled = face?.confirmed && others.length === 0;
  return (
    <div className="main-picture who-is">
      <FacePicture face={id} alt={text.exampleFace} />
      {face && (
        <div>
          <p>
            {text.whoIsExample(name, face.confirmed)}{" "}
            {person && name && (
              <Link to={`/people/${String(person.id)}`}>
                {text.aboutPerson(name)}
              </Link>
            )}
          </p>
          <p role="status">
            {others.length > 0 && text.alsoChosen(others.length)}
          </p>
          {mayChange && person && name && !isSettled && (
            <button
              type="button"
              className="main"
              aria-disabled={busy}
              onClick={() => {
                giveTo(person, all);
              }}
            >
              {text.thisIs(name)}
            </button>
          )}
          {mayChange && (
            <NameForm
              // Empty again once the name was used.
              key={`${String(person?.id)} ${String(face.confirmed)}`}
              label={name ? text.someoneElseIs : text.whoIsThis}
              button={text.saveName}
              busy={busy}
              people={people.filter((one) => one.id !== person?.id)}
              onPerson={(other) => {
                giveTo(other, all);
              }}
              onName={(newName) => {
                giveToName(newName, all);
              }}
            />
          )}
        </div>
      )}
      {question}
    </div>
  );
}
