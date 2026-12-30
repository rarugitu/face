import { type KeyboardEvent, useId, useState } from "react";
import { Link } from "react-router";
import { faceAddress, type Person } from "../api";
import { text } from "../text/en";

/** Without accents and capitals, so that "lukasz" finds "Łukasz". */
const simplify = (name: string) =>
  name
    .normalize("NFD")
    .replace(/\p{M}/gu, "")
    .toLowerCase()
    .replaceAll("ł", "l")
    .trim();

/** A list of people to tick. Those who are ticked always stay in sight. */
export function PeopleChoice(props: {
  label: string;
  hint: string;
  people: Person[];
  chosen: number[];
  startsOpen: boolean;
  onChange: (person: number, isChosen: boolean) => void;
}) {
  const { label, people, chosen } = props;
  const [startsOpen] = useState(props.startsOpen); // after that, the browser keeps it
  const [typed, setTyped] = useState("");
  const [justChosen, setJustChosen] = useState("");
  const id = useId();

  const wanted = simplify(typed);
  const fits = (person: Person) => simplify(person.name ?? "").includes(wanted);
  const isChosen = (person: Person) => chosen.includes(person.id);
  const found = people.filter(fits);
  const shown = people.filter((person) => isChosen(person) || fits(person));

  function press(event: KeyboardEvent) {
    if (event.key !== "Enter" || event.nativeEvent.isComposing || !typed)
      return;
    event.preventDefault(); // it would start the search
    const [person, ...others] = found.filter((one) => !isChosen(one));
    if (!person || others.length > 0) return;
    props.onChange(person.id, true);
    setJustChosen(person.name ?? "");
    setTyped("");
  }

  let status = "";
  if (wanted) status = text.peopleFound(found.length);
  else if (justChosen) status = text.personChosen(justChosen);

  return (
    <details open={startsOpen}>
      <summary>
        {text.chosenPeople(
          label,
          people.filter(isChosen).map((person) => person.name ?? ""),
        )}
      </summary>
      <fieldset aria-describedby={`${id}-hint`}>
        <legend>{label}</legend>
        <p id={`${id}-hint`}>{props.hint}</p>
        {people.length === 0 ? (
          <p>
            {text.nobodyNamed} <Link to="/people">{text.toPeople}</Link>
          </p>
        ) : (
          <>
            <div className="field">
              <label htmlFor={id}>{text.findPerson}</label>
              <input
                id={id}
                type="search"
                autoComplete="off"
                aria-describedby={`${id}-enter`}
                value={typed}
                onChange={(event) => {
                  setTyped(event.target.value);
                  setJustChosen("");
                }}
                onKeyDown={press}
              />
              <small id={`${id}-enter`}>{text.findPersonHint}</small>
            </div>
            <p role="status">{status}</p>
            <ul>
              {shown.map((person) => (
                <li key={person.id}>
                  <label className="choice">
                    <input
                      type="checkbox"
                      checked={isChosen(person)}
                      onChange={(event) => {
                        props.onChange(person.id, event.target.checked);
                      }}
                    />
                    {person.face_id === null ? (
                      <span className="face" />
                    ) : (
                      <img
                        className="face"
                        src={faceAddress(person.face_id)}
                        alt=""
                        loading="lazy"
                      />
                    )}
                    {text.withPhotos(person.name ?? "", person.photos)}
                  </label>
                </li>
              ))}
            </ul>
          </>
        )}
      </fieldset>
    </details>
  );
}
