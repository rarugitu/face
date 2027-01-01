import {
  type RefObject,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { Link, useLocation, useNavigate } from "react-router";
import {
  getPeople,
  getProgress,
  hidePeople,
  mergePeople,
  namePerson,
  type PeoplePage as SomePeople,
  peopleWithThatName,
  type Person,
  RequestFailed,
  type ScanProgress,
} from "../api";
import { FacePicture } from "../parts/FacePicture";
import { useMayChange } from "../parts/mayChange";
import { NameForm } from "../parts/NameForm";
import { Page } from "../parts/Page";
import { SamePerson, type SamePersonQuestion } from "../parts/SamePerson";
import { ScanStatus } from "../parts/ScanStatus";
import { findByName } from "../parts/suggestPeople";
import { useChange } from "../parts/useChange";
import { useKeepInPlace } from "../parts/useKeepInPlace";
import { useMessage, useUndone } from "../parts/useMessage";
import { useRepeat } from "../parts/useRepeat";
import { text } from "../text";

const GROUPS_AT_ONCE = 60;
/** The scanner puts faces into groups a moment after a scan or a change. */
const LOOKS_AFTERWARDS = 3;

/**
 * A group on the screen. It keeps its place whatever happens to it, so that nothing moves while
 * someone is typing or clicking.
 */
interface Group {
  person: Person;
  state: "open" | "named" | "hidden" | "gone";
}

const isOpen = (group: Group) => group.state === "open";
const cardId = (id: number) => `group-${String(id)}`;
const UPDATE_BUTTON = "update-groups";
const HIDDEN_SUMMARY = "hidden-people";

/** Updates the groups on the screen in their places, and adds others at the end. */
function updateGroups(
  shown: Group[],
  found: SomePeople,
  most: number,
): Group[] {
  const byId = new Map(found.people.map((person) => [person.id, person]));
  const foundAll = found.people.length >= found.total;
  const groups = shown.map((group): Group => {
    const person = byId.get(group.person.id);
    if (person) return { person, state: "open" };
    return isOpen(group) && foundAll ? { ...group, state: "gone" } : group;
  });
  const known = new Set(shown.map((group) => group.person.id));
  const missing = Math.max(0, most - groups.filter(isOpen).length);
  const others = found.people.filter((person) => !known.has(person.id));
  return [
    ...groups,
    ...others
      .slice(0, missing)
      .map((person): Group => ({ person, state: "open" })),
  ];
}

function PersonLink(props: { person: Person }) {
  const { person } = props;
  return (
    <Link to={`/people/${String(person.id)}`}>
      <FacePicture face={person.face_id} alt="" />
      {person.name ?? text.groupWithoutName}{" "}
      <small>{text.photoCount(person.photos, person.movies)}</small>
    </Link>
  );
}

/** People with a name, and a field that leaves only some of them. */
function NamedPeople(props: {
  people: Person[];
  field: RefObject<HTMLInputElement | null>;
}) {
  const { people, field } = props;
  const navigate = useNavigate();
  const { state } = useLocation() as { state: { typed?: string } | null };
  const [typed, setTyped] = useState(state?.typed ?? "");
  const found = findByName(people, typed);
  const isFiltered = typed.trim() !== "";

  return (
    <>
      {(people.length > 1 || isFiltered) && (
        <div className="find-people">
          <div className="field">
            <label htmlFor="find-person">{text.findPerson}</label>
            <input
              ref={field}
              id="find-person"
              type="search"
              autoComplete="off"
              aria-describedby="find-person-hint"
              value={typed}
              onChange={({ target }) => {
                setTyped(target.value);
                // For coming back from the page of a person. Names do not belong in an address.
                void navigate(".", {
                  replace: true,
                  state: { typed: target.value },
                });
              }}
              onKeyDown={(event) => {
                if (event.key !== "Enter" || event.nativeEvent.isComposing)
                  return;
                const [person, ...others] = found;
                if (isFiltered && person && others.length === 0)
                  void navigate(`/people/${String(person.id)}`);
              }}
            />
            <small id="find-person-hint">{text.openPersonHint}</small>
          </div>
          <p role="status">{isFiltered && text.peopleFound(found.length)}</p>
        </div>
      )}
      <ul className="people">
        {found.map((person) => (
          <li key={person.id}>
            <PersonLink person={person} />
          </li>
        ))}
      </ul>
    </>
  );
}

function GroupCard(props: {
  group: Group;
  number: number;
  people: Person[];
  busy: boolean;
  chosen: boolean;
  onChoose: (chosen: boolean) => void;
  onName: (name: string) => void;
  onPerson: (person: Person) => void;
  onShowAgain: () => void;
}) {
  const { number } = props;
  const { person, state } = props.group;
  const mayChange = useMayChange();
  if (state === "named")
    return (
      <li>
        {/* With the newest numbers. */}
        <PersonLink
          person={props.people.find((one) => one.id === person.id) ?? person}
        />
      </li>
    );
  if (state !== "open")
    return (
      <li>
        <FacePicture face={person.face_id} alt="" />
        <p>{state === "gone" ? text.groupGone : text.hiddenNow}</p>
        {state === "hidden" && (
          <button
            type="button"
            aria-label={text.showAgainWho(text.groupNumber(number))}
            onClick={props.onShowAgain}
          >
            {text.showAgain}
          </button>
        )}
      </li>
    );
  const id = cardId(person.id);
  return (
    <li>
      <Link to={`/people/${String(person.id)}`}>
        <FacePicture face={person.face_id} alt={text.facesOfGroup(number)} />
      </Link>
      <small id={`${id}-photos`}>
        {text.photoCount(person.photos, person.movies)}
      </small>
      {mayChange && (
        <>
          <NameForm
            label={text.whoIsGroup(number)}
            button={text.saveName}
            people={props.people}
            fieldId={id}
            describedBy={`${id}-photos`}
            busy={props.busy}
            onName={props.onName}
            onPerson={props.onPerson}
          />
          <label className="choice">
            <input
              type="checkbox"
              checked={props.chosen}
              onChange={(event) => {
                props.onChoose(event.target.checked);
              }}
            />
            {text.chooseGroup(number)}
          </label>
        </>
      )}
    </li>
  );
}

function Nobody(props: { progress: ScanProgress; scanning: boolean }) {
  const { progress, scanning } = props;
  if (scanning) return <p>{text.peopleDuringScan}</p>;
  if (progress.photos > 0) return <p>{text.noPeople}</p>;
  return (
    <>
      <p>{text.peopleBeforePhotos}</p>
      <Link to="/">{text.toPhotos}</Link>
    </>
  );
}

/** Everyone in the photos: people with a name, then groups that need one, then hidden ones. */
export function PeoplePage(props: { onLoggedOut: () => void }) {
  const { onLoggedOut } = props;
  const [progress, setProgress] = useState<ScanProgress>();
  const [named, setNamed] = useState<Person[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [groupCount, setGroupCount] = useState(0);
  const [most, setMost] = useState(GROUPS_AT_ONCE);
  const [hidden, setHidden] = useState<SomePeople>({ total: 0, people: [] });
  const [hiddenIsOpen, setHiddenIsOpen] = useState(false);
  const [chosen, setChosen] = useState<ReadonlySet<number>>(new Set());
  const [question, setQuestion] = useState<SamePersonQuestion>();
  const [failed, setFailed] = useState(false);
  const [looksLeft, setLooksLeft] = useState(LOOKS_AFTERWARDS);
  const newestLook = useRef(0);
  const showMessage = useMessage();
  const undone = useUndone();
  const mayChange = useMayChange();

  /** `anew` also puts the groups in order again, and leaves out those that are done. */
  const look = useCallback(
    async (anew = false) => {
      const number = ++newestLook.current;
      try {
        // The progress first: when it says that all is done, the lists that follow are complete.
        const nextProgress = await getProgress();
        const [nextNamed, unnamed, nextHidden] = await Promise.all([
          getPeople("named"),
          getPeople("unnamed", most),
          getPeople("hidden", hiddenIsOpen ? Infinity : 1),
        ]);
        if (number !== newestLook.current) return; // a later look knows better
        setProgress(nextProgress);
        setNamed(nextNamed.people);
        setGroups((shown) => updateGroups(anew ? [] : shown, unnamed, most));
        setGroupCount(unnamed.total);
        setHidden(nextHidden);
        setFailed(false);
        const goesOn = nextProgress.waiting > 0 || nextProgress.checking;
        setLooksLeft((left) =>
          goesOn ? LOOKS_AFTERWARDS : Math.max(0, left - 1),
        );
      } catch (error) {
        if (number !== newestLook.current) return;
        if (error instanceof RequestFailed && error.status === 401)
          onLoggedOut();
        else setFailed(true);
      }
    },
    [hiddenIsOpen, most, onLoggedOut],
  );
  useEffect(() => {
    void Promise.resolve().then(() => look());
  }, [look, undone]);
  useRepeat(look, looksLeft > 0);

  // What had the focus can disappear: a field once its group has a name, for example.
  const focusAfterwards = useRef<(groups: Group[]) => string>(undefined);
  function focusNextGroup(after: (shown: Group[]) => number) {
    focusAfterwards.current = (shown) => {
      const next = shown.slice(after(shown) + 1).find(isOpen);
      return next ? cardId(next.person.id) : UPDATE_BUTTON;
    };
  }
  useEffect(() => {
    const next = focusAfterwards.current?.(groups);
    focusAfterwards.current = undefined;
    if (next && document.activeElement === document.body)
      document.getElementById(next)?.focus();
  }, [groups, hidden]);

  const { busy, change } = useChange(onLoggedOut, (gone) => {
    setLooksLeft(LOOKS_AFTERWARDS);
    if (gone) focusNextGroup(() => -1);
    return look(gone);
  });

  const groupsSection = useRef<HTMLElement>(null);
  const findField = useRef<HTMLInputElement>(null);
  useKeepInPlace(groupsSection, findField);

  function setGroup(id: number, group: Group) {
    setGroups((shown) =>
      shown.map((one) => (one.person.id === id ? group : one)),
    );
  }

  /** The group is this person now. Goes on to the next one. */
  function finish(group: Person, person: Person) {
    focusNextGroup((shown) => shown.findIndex((one) => one.person === person));
    setGroup(group.id, { person, state: "named" });
    showMessage(text.named(person.name ?? ""));
  }

  function ask(group: Person, name: string, people: Person[]) {
    setQuestion({
      title: text.sameNameTitle(name),
      explanation: `${text.sameNameExplanation(name)} ${text.mergeWarning}`,
      face: group.face_id,
      people,
      onSame: (person) =>
        void change(async () => {
          finish(group, await mergePeople(person.id, [group.id]));
          return undefined;
        }),
      other: {
        button: text.otherPerson(name),
        onChoose: () => {
          giveName(group, name, true);
        },
      },
    });
  }

  function giveName(group: Person, name: string, sameName = false) {
    void change(async () => {
      try {
        finish(group, await namePerson(group.id, name, sameName));
      } catch (error) {
        const people = peopleWithThatName(error);
        if (!people) throw error;
        ask(group, name, people);
      }
      return undefined;
    });
  }

  const open = groups.filter(isOpen).map((group) => group.person.id);
  const chosenGroups = open.filter((id) => chosen.has(id));
  const allChosen = open.length > 0 && chosenGroups.length === open.length;

  function hideChosen() {
    if (chosenGroups.length === 0) return;
    void change(async () => {
      await hidePeople(chosenGroups, true);
      const done = new Set(chosenGroups);
      setGroups((shown) =>
        shown.map((group) =>
          done.has(group.person.id) ? { ...group, state: "hidden" } : group,
        ),
      );
      setChosen(new Set());
      showMessage(text.groupsHidden(done.size));
      return undefined;
    });
  }

  function showAgain(person: Person, next: string) {
    void change(async () => {
      await hidePeople([person.id], false);
      focusAfterwards.current = () => next;
      setGroup(person.id, { person, state: "open" });
      setHidden(({ total, people }) => ({
        total: total - 1,
        people: people.filter((one) => one.id !== person.id),
      }));
      showMessage(text.personIsShown);
      return undefined;
    });
  }

  const scanning = !!progress && (progress.waiting > 0 || progress.checking);
  const nobody = named.length + groups.length + groupCount + hidden.total === 0;

  return (
    <Page title={text.people}>
      {failed && (
        <p className="problem" role="alert">
          {text.serverProblem}
        </p>
      )}
      {!progress && !failed && <p>{text.loading}</p>}
      <div className="keeps-place">
        {scanning && progress.total > 0 && <ScanStatus progress={progress} />}
        {progress && nobody && (
          <Nobody progress={progress} scanning={scanning} />
        )}
        {named.length > 0 && <NamedPeople people={named} field={findField} />}
        {progress && !nobody && (mayChange || groupCount > 0) && (
          <section ref={groupsSection}>
            <h2>
              {mayChange
                ? text.groups(groupCount)
                : text.groupsForVisitors(groupCount)}
            </h2>
            {mayChange && (
              <>
                <p>{groupCount > 0 ? text.groupsHint : text.noGroups}</p>
                <div className="tools">
                  <button
                    type="button"
                    id={UPDATE_BUTTON}
                    onClick={() => void look(true)}
                  >
                    {text.updateList}
                  </button>
                  {groups.length > 0 && (
                    <>
                      <button
                        type="button"
                        aria-disabled={open.length === 0}
                        onClick={() => {
                          setChosen(new Set(allChosen ? [] : open));
                        }}
                      >
                        {allChosen ? text.chooseNone : text.chooseAll}
                      </button>
                      <button
                        type="button"
                        aria-disabled={chosenGroups.length === 0 || busy}
                        onClick={hideChosen}
                      >
                        {text.hideChosen(chosenGroups.length)}
                      </button>
                    </>
                  )}
                </div>
              </>
            )}
            <ul className="people groups">
              {groups.map((group, index) => (
                <GroupCard
                  // The same person can be here several times, after merging groups into them.
                  key={`${group.state} ${String(group.person.id)} ${group.state === "named" ? String(index) : ""}`}
                  group={group}
                  number={index + 1}
                  people={named}
                  busy={busy}
                  chosen={chosen.has(group.person.id)}
                  onChoose={(choose) => {
                    const next = new Set(chosen);
                    if (choose) next.add(group.person.id);
                    else next.delete(group.person.id);
                    setChosen(next);
                  }}
                  onName={(name) => {
                    giveName(group.person, name);
                  }}
                  onPerson={(person) => {
                    ask(group.person, person.name ?? "", [person]);
                  }}
                  onShowAgain={() => {
                    showAgain(group.person, cardId(group.person.id));
                  }}
                />
              ))}
            </ul>
            {groupCount > open.length && (
              <button
                type="button"
                onClick={() => {
                  // In case this button disappears.
                  focusNextGroup(() => groups.length - 1);
                  setMost(open.length + GROUPS_AT_ONCE);
                }}
              >
                {text.moreGroups}
              </button>
            )}
          </section>
        )}
        {(hidden.total > 0 || hiddenIsOpen) && (
          <details
            onToggle={(event) => {
              setHiddenIsOpen(event.currentTarget.open);
            }}
          >
            <summary id={HIDDEN_SUMMARY}>
              {text.hiddenPeople(hidden.total)}
            </summary>
            {hiddenIsOpen && (
              <ul className="people">
                {hidden.people.map((person) => (
                  <li key={person.id}>
                    <PersonLink person={person} />
                    {mayChange && (
                      <button
                        type="button"
                        aria-label={text.showAgainWho(
                          person.name ?? text.groupWithoutName,
                        )}
                        onClick={() => {
                          showAgain(person, HIDDEN_SUMMARY);
                        }}
                      >
                        {text.showAgain}
                      </button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </details>
        )}
      </div>
      {question && (
        <SamePerson
          question={question}
          onClose={() => {
            setQuestion(undefined);
          }}
        />
      )}
    </Page>
  );
}
