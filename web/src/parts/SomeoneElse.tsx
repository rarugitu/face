import { useEffect, useState } from "react";
import { Link } from "react-router";
import { getPeople, type Person, type Question } from "../api";
import { text } from "../text";
import { Dialog } from "./Dialog";
import { FacePicture } from "./FacePicture";
import { NameForm } from "./NameForm";
import { useChange } from "./useChange";
import { useGiveFaces } from "./useGiveFaces";

/**
 * Says who a doubtful face really is, when it is not the person in the question. Give it another key
 * each time someone asks for it. It closes before saving, because messages are below a dialog.
 */
export function SomeoneElse(props: {
  question: Question;
  onNamed: (question: Question, name: string, answers: number[]) => void;
  /** The face or person is not in the library any more. */
  onGone: () => void;
  onLoggedOut: () => void;
}) {
  const { question, onLoggedOut } = props;
  const [isOpen, setIsOpen] = useState(true);
  const [people, setPeople] = useState<Person[]>([]);
  useEffect(() => {
    getPeople("named").then(
      (named) => {
        setPeople(named.people);
      },
      () => {
        // Typing a whole name works without the list.
      },
    );
  }, []);

  const { change } = useChange(onLoggedOut, (gone) => {
    if (gone) props.onGone();
    return Promise.resolve();
  });
  const face = question.face_id;
  const {
    giveTo,
    giveToName,
    question: sameName,
  } = useGiveFaces(
    change,
    ({ name, answers }) => {
      props.onNamed(question, name ?? "", answers);
    },
    question.person.id,
  );

  function close() {
    setIsOpen(false);
  }

  if (!isOpen) return sameName;
  return (
    <Dialog title={text.whoIsThis} onClose={close}>
      <div className="example-face">
        <FacePicture face={face} alt={text.askedFace} />
      </div>
      <p>{text.someoneElseHint}</p>
      <NameForm
        label={text.personName}
        button={text.saveName}
        people={people.filter((one) => one.id !== question.person.id)}
        onPerson={(person) => {
          close();
          giveTo(person, [face]);
        }}
        onName={(name) => {
          close();
          giveToName(name, [face]);
        }}
        extraButton={
          <button type="button" onClick={close}>
            {text.cancel}
          </button>
        }
      />
      <p>
        <Link to={`/search/face/${String(face)}`}>
          {text.someoneElseSimilar}
        </Link>
      </p>
    </Dialog>
  );
}
