import {
  type KeyboardEvent,
  type ReactNode,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import type { Person } from "../api";
import { text } from "../text";
import { FacePicture } from "./FacePicture";
import { suggestPeople } from "./suggestPeople";

/**
 * Asks for a name, and offers people who have one already.
 *
 * The keyboard stays in the field. The arrow keys go through the suggestions, Enter takes the marked
 * one or else the typed name, and Escape closes the suggestions.
 */
export function NameForm(props: {
  label: string;
  button: string;
  /** Whom to offer. */
  people: Person[];
  onName: (name: string) => void;
  onPerson: (person: Person) => void;
  busy?: boolean;
  problem?: string;
  /** The id of the field, for moving the focus there. */
  fieldId?: string;
  describedBy?: string;
  extraButton?: ReactNode;
}) {
  const ownId = useId();
  const id = props.fieldId ?? ownId;
  const { busy = false } = props;
  const [typed, setTyped] = useState("");
  const [open, setOpen] = useState(false);
  const [marked, setMarked] = useState(-1);
  const list = useRef<HTMLDivElement>(null);
  const suggestions = open ? suggestPeople(props.people, typed) : [];
  const isOpen = suggestions.length > 0;
  const optionId = (index: number) => `${id}-option-${String(index)}`;

  useEffect(() => {
    if (isOpen) list.current?.scrollIntoView({ block: "nearest" });
  }, [isOpen]);

  function close() {
    setOpen(false);
    setMarked(-1);
  }

  function choose(person: Person) {
    close();
    if (!busy) props.onPerson(person);
  }

  function press(event: KeyboardEvent) {
    if (event.nativeEvent.isComposing) return;
    const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
    if (step) {
      event.preventDefault();
      const offered = suggestPeople(props.people, typed).length;
      setOpen(true);
      // One more place than there are suggestions: the text field itself.
      setMarked(((marked + 1 + step + offered + 1) % (offered + 1)) - 1);
    } else if (event.key === "Escape" && isOpen) {
      event.preventDefault(); // so that a dialog around it stays open
      close();
    } else if (event.key === "Enter") {
      const person = suggestions[marked];
      // Holding Enter must not name one group after another.
      if (person ?? event.repeat) event.preventDefault();
      if (person && !event.repeat) choose(person);
    }
  }

  return (
    <form
      className="field name-form"
      aria-busy={busy}
      onSubmit={(event) => {
        event.preventDefault();
        close();
        const name = typed.trim();
        if (name && !busy) props.onName(name);
      }}
    >
      <label htmlFor={id}>{props.label}</label>
      <div className="row">
        <input
          id={id}
          type="text"
          role="combobox"
          required
          maxLength={100}
          autoComplete="off"
          readOnly={busy}
          value={typed}
          aria-autocomplete="list"
          aria-expanded={isOpen}
          aria-controls={isOpen ? `${id}-list` : undefined}
          aria-activedescendant={marked >= 0 ? optionId(marked) : undefined}
          aria-describedby={props.describedBy}
          onChange={(event) => {
            setTyped(event.target.value);
            setOpen(event.target.value.trim() !== "");
            setMarked(-1);
          }}
          onKeyDown={press}
          onBlur={close}
        />
        {!props.extraButton && (
          <button type="submit" aria-disabled={busy}>
            {props.button}
          </button>
        )}
      </div>
      {isOpen && (
        <div
          className="suggestions"
          id={`${id}-list`}
          role="listbox"
          aria-label={text.knownPeople}
          ref={list}
        >
          {suggestions.map((person, index) => (
            // The field handles the keyboard, so these never have the focus themselves.
            // eslint-disable-next-line jsx-a11y/click-events-have-key-events
            <div
              key={person.id}
              id={optionId(index)}
              role="option"
              tabIndex={-1}
              aria-selected={index === marked}
              onMouseDown={(event) => {
                event.preventDefault(); // keeps the focus in the field
              }}
              onClick={() => {
                choose(person);
              }}
            >
              <FacePicture face={person.face_id} alt="" />
              <span>
                {person.name}{" "}
                <small>{text.photoCount(person.photos, person.movies)}</small>
              </span>
            </div>
          ))}
        </div>
      )}
      {props.problem && (
        <p className="problem" role="alert">
          {props.problem}
        </p>
      )}
      {props.extraButton && (
        <div className="buttons">
          <button type="submit" className="main">
            {props.button}
          </button>
          {props.extraButton}
        </div>
      )}
    </form>
  );
}
