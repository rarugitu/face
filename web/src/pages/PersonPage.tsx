import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";
import {
  choosePicture,
  deletePerson,
  type FacePage,
  forgetPicture,
  getFaces,
  getPeople,
  getPerson,
  hidePeople,
  mergePeople,
  moveFaces,
  namePerson,
  newPerson,
  peopleWithThatName,
  type Person,
  RequestFailed,
  takeFacesAway,
} from "../api";
import { Dialog } from "../parts/Dialog";
import { FacePicture } from "../parts/FacePicture";
import { Field, Form } from "../parts/Form";
import { NameForm } from "../parts/NameForm";
import { Page } from "../parts/Page";
import { Pages } from "../parts/Pages";
import { SamePerson, type SamePersonQuestion } from "../parts/SamePerson";
import { peopleCalled } from "../parts/suggestPeople";
import { useChange } from "../parts/useChange";
import { useMessage } from "../parts/useMessage";
import { FROM_LIST } from "../parts/useViewer";
import { text } from "../text/en";
import { NotFoundPage } from "./NotFoundPage";

const FACES_ON_A_PAGE = 60; // what the server gives

const hasStatus = (error: unknown, ...statuses: number[]) =>
  error instanceof RequestFailed && statuses.includes(error.status);

/** Everything about one person or group, at an address of its own. */
export function PersonPage(props: { onLoggedOut: () => void }) {
  const { id = "" } = useParams();
  if (!/^[1-9]\d{0,14}$/.test(id)) return <NotFoundPage />;
  // The key starts from nothing when someone goes from one person to another.
  return <OnePerson key={id} id={Number(id)} onLoggedOut={props.onLoggedOut} />;
}

function CancelButton(props: { onClick: () => void }) {
  return (
    <button type="button" onClick={props.onClick}>
      {text.cancel}
    </button>
  );
}

/** Asks who the same person is. Only accepts people who are in the library already. */
function MergeDialog(props: {
  name: string;
  people: Person[];
  onPeople: (people: Person[]) => void;
  onClose: () => void;
}) {
  const [problem, setProblem] = useState<string>();
  return (
    <Dialog title={text.mergeTitle(props.name)} onClose={props.onClose}>
      <p>{text.mergeHint(props.name)}</p>
      <NameForm
        label={text.name}
        button={text.next}
        people={props.people}
        problem={problem}
        onPerson={(person) => {
          props.onPeople([person]);
        }}
        onName={(name) => {
          const found = peopleCalled(props.people, name);
          if (found.length > 0) props.onPeople(found);
          else setProblem(text.nobodyWithThatName);
        }}
        extraButton={<CancelButton onClick={props.onClose} />}
      />
    </Dialog>
  );
}

function OnePerson(props: { id: number; onLoggedOut: () => void }) {
  const { id, onLoggedOut } = props;
  const [person, setPerson] = useState<Person>();
  const [faces, setFaces] = useState<FacePage>();
  // The last face of each page before this one. Empty on the first page.
  const [pagesBefore, setPagesBefore] = useState<number[]>([]);
  const [others, setOthers] = useState<Person[]>([]);
  const [chosen, setChosen] = useState<ReadonlySet<number>>(new Set());
  const [state, setState] = useState<"ready" | "gone" | "problem">("ready");
  const [dialog, setDialog] = useState<
    "rename" | "merge" | "move" | "delete"
  >();
  const [question, setQuestion] = useState<SamePersonQuestion>();
  const newestLook = useRef(0);
  const navigate = useNavigate();
  const showMessage = useMessage();

  const look = useCallback(async () => {
    const number = ++newestLook.current;
    try {
      const [nextPerson, nextFaces, named] = await Promise.all([
        getPerson(id),
        getFaces(id, pagesBefore.at(-1)),
        getPeople("named"),
      ]);
      if (number !== newestLook.current) return; // a later look knows better
      setPerson(nextPerson);
      setFaces(nextFaces);
      setOthers(named.people.filter((one) => one.id !== id));
      setState("ready");
      // Every face on this page has gone to someone else.
      if (nextFaces.faces.length === 0 && pagesBefore.length > 0)
        setPagesBefore([]);
    } catch (error) {
      if (number !== newestLook.current) return;
      if (hasStatus(error, 401)) onLoggedOut();
      else setState(hasStatus(error, 404, 422) ? "gone" : "problem");
    }
  }, [id, onLoggedOut, pagesBefore]);
  useEffect(() => {
    void Promise.resolve().then(look);
  }, [look]);

  const { busy, change } = useChange(onLoggedOut, look);

  if (state === "gone")
    return (
      <Page title={text.personGone}>
        <p>{text.personGoneExplanation}</p>
        <Link to="/people">{text.toPeople}</Link>
      </Page>
    );
  if (!person || !faces)
    return (
      <Page title={text.person}>
        {state === "problem" ? (
          <>
            <p className="problem" role="alert">
              {text.serverProblem}
            </p>
            <button type="button" onClick={() => void look()}>
              {text.tryAgain}
            </button>
          </>
        ) : (
          <p>{text.loading}</p>
        )}
      </Page>
    );

  const name = person.name ?? text.groupWithoutName;
  const isGroup = person.name === null;
  const chosenFaces = [...chosen];
  const nobodyChosen = chosenFaces.length === 0 || busy;
  const onlyFace =
    chosenFaces.length === 1 && !busy ? chosenFaces[0] : undefined;

  function closeDialog() {
    setDialog(undefined);
  }

  /** Puts this person into another one, who keeps the name, and opens that page. */
  function mergeInto(other: Person) {
    void change(async () => {
      const merged = await mergePeople(other.id, [id]);
      showMessage(text.merged(merged.name ?? ""));
      await navigate(`/people/${String(merged.id)}`, { replace: true });
      return "left";
    });
  }

  function askBeforeMergingInto(
    newName: string,
    people: Person[],
    face: number | null,
  ) {
    setQuestion({
      title: text.sameNameTitle(newName),
      explanation: `${text.sameNameExplanation(newName)} ${text.mergeWarning}`,
      face,
      people,
      onSame: mergeInto,
      other: {
        button: text.otherPerson(newName),
        onChoose: () => {
          giveName(newName, face, true);
        },
      },
    });
  }

  function giveName(newName: string, face: number | null, sameName = false) {
    void change(async () => {
      try {
        const renamed = await namePerson(id, newName, sameName);
        setPerson(renamed);
        showMessage(text.named(renamed.name ?? ""));
      } catch (error) {
        const people = peopleWithThatName(error);
        if (!people) throw error;
        askBeforeMergingInto(newName, people, face);
      }
      return undefined;
    });
  }

  function askBeforeMerging(people: Person[]) {
    closeDialog();
    setQuestion({
      title: text.mergeSure(name, people[0]?.name ?? ""),
      explanation: text.mergeExplanation(name),
      face: person?.face_id ?? null,
      people,
      onSame: (other) =>
        void change(async () => {
          await mergePeople(id, [other.id]);
          showMessage(text.merged(name));
          return undefined;
        }),
    });
  }

  /** Does something with the chosen faces, and says so. */
  function changeFaces(act: () => Promise<string | undefined>) {
    if (nobodyChosen) return;
    void change(async () => {
      const message = await act();
      if (message === undefined) return undefined;
      setChosen(new Set());
      showMessage(message);
      return undefined;
    });
  }

  function moveTo(other: Person) {
    changeFaces(async () => {
      const moved = await moveFaces(other.id, chosenFaces);
      return text.facesMoved(chosenFaces.length, moved.name ?? "");
    });
  }

  function moveToName(newName: string, sameName = false) {
    changeFaces(async () => {
      try {
        const moved = await newPerson(chosenFaces, newName, sameName);
        return text.facesMoved(chosenFaces.length, moved.name ?? "");
      } catch (error) {
        const people = peopleWithThatName(error);
        if (!people) throw error;
        setQuestion({
          title: text.sameNameTitle(newName),
          explanation: text.sameNameExplanation(newName),
          face: chosenFaces[0] ?? null,
          people,
          onSame: moveTo,
          other: {
            button: text.otherPerson(newName),
            onChoose: () => {
              moveToName(newName, true);
            },
          },
        });
        return undefined;
      }
    });
  }

  function hide(hidden: boolean) {
    void change(async () => {
      await hidePeople([id], hidden);
      showMessage(hidden ? text.personWasHidden : text.personIsShown);
      return undefined;
    });
  }

  function pickAutomatically() {
    if (!person?.face_chosen) return;
    void change(async () => {
      await forgetPicture(id);
      showMessage(text.mainPicturePicked);
      return undefined;
    });
  }

  return (
    <Page title={name}>
      {state === "problem" && (
        <p className="problem" role="alert">
          {text.serverProblem}
        </p>
      )}
      <p>
        {text.photoCount(person.photos)}
        {person.hidden && ` · ${text.personHidden}`}
      </p>
      {person.face_id !== null && (
        <div className="main-picture">
          <FacePicture face={person.face_id} alt={text.mainPicture} />
          <div>
            <p>
              {person.face_chosen
                ? text.mainPictureChosen
                : text.mainPictureAutomatic}
            </p>
            {/* Always here, so that the focus is not lost after using it. */}
            <button
              type="button"
              aria-disabled={!person.face_chosen || busy}
              onClick={pickAutomatically}
            >
              {text.pickAutomatically}
            </button>
          </div>
        </div>
      )}
      {isGroup && (
        <div className="narrow-form">
          <NameForm
            label={text.whoIsThis}
            button={text.saveName}
            people={others}
            busy={busy}
            onName={(newName) => {
              giveName(newName, person.face_id);
            }}
            onPerson={(other) => {
              askBeforeMergingInto(other.name ?? "", [other], person.face_id);
            }}
          />
        </div>
      )}
      <div className="buttons">
        {person.photos > 0 && (
          <Link className="button" to={`/search?with=${String(id)}`}>
            {isGroup ? text.allPhotosOfGroup : text.allPhotosOf(name)}
          </Link>
        )}
        {!isGroup && (
          <>
            <button
              type="button"
              onClick={() => {
                setDialog("rename");
              }}
            >
              {text.rename}
            </button>
            <button
              type="button"
              onClick={() => {
                setDialog("merge");
              }}
            >
              {text.merge}
            </button>
          </>
        )}
        <button
          type="button"
          aria-disabled={busy}
          onClick={() => {
            hide(!person.hidden);
          }}
        >
          {person.hidden ? text.showAgain : text.hide}
        </button>
        {!isGroup && (
          <button
            type="button"
            onClick={() => {
              setDialog("delete");
            }}
          >
            {text.deletePerson}
          </button>
        )}
      </div>
      <section>
        <h2>{text.faces(person.faces)}</h2>
        {person.faces === 0 ? (
          <p>{text.noFacesOfPerson}</p>
        ) : (
          <>
            <p>{text.facesHint}</p>
            <div className="tools">
              <span role="status">{text.chosenFaces(chosenFaces.length)}</span>
              <button
                type="button"
                onClick={() => {
                  setChosen(
                    new Set([
                      ...chosenFaces,
                      ...faces.faces.map((face) => face.id),
                    ]),
                  );
                }}
              >
                {text.chooseAllFaces}
              </button>
              <button
                type="button"
                aria-disabled={chosenFaces.length === 0}
                onClick={() => {
                  setChosen(new Set());
                }}
              >
                {text.chooseNone}
              </button>
              <button
                type="button"
                aria-disabled={nobodyChosen}
                onClick={() => {
                  changeFaces(async () => {
                    await moveFaces(id, chosenFaces);
                    return text.facesConfirmed(chosenFaces.length);
                  });
                }}
              >
                {text.confirmFaces}
              </button>
              <button
                type="button"
                aria-disabled={onlyFace === undefined}
                onClick={() => {
                  if (onlyFace === undefined) return;
                  changeFaces(async () => {
                    await choosePicture(id, onlyFace);
                    return text.mainPictureChanged;
                  });
                }}
              >
                {text.useAsMainPicture}
              </button>
              <button
                type="button"
                aria-disabled={nobodyChosen}
                onClick={() => {
                  if (!nobodyChosen) setDialog("move");
                }}
              >
                {text.moveFaces}
              </button>
              <button
                type="button"
                aria-disabled={nobodyChosen}
                onClick={() => {
                  changeFaces(async () => {
                    await takeFacesAway(id, chosenFaces);
                    return text.facesTakenAway(chosenFaces.length);
                  });
                }}
              >
                {isGroup ? text.takeOutOfGroup : text.takeFacesAway(name)}
              </button>
            </div>
          </>
        )}
        <ul className="people faces">
          {faces.faces.map((face, index) => (
            <li key={face.id}>
              <label>
                <input
                  type="checkbox"
                  checked={chosen.has(face.id)}
                  onChange={(event) => {
                    const next = new Set(chosen);
                    if (event.target.checked) next.add(face.id);
                    else next.delete(face.id);
                    setChosen(next);
                  }}
                />
                <FacePicture
                  face={face.id}
                  alt={text.faceNumber(
                    pagesBefore.length * FACES_ON_A_PAGE + index + 1,
                  )}
                />{" "}
                {face.confirmed && <small>{text.confirmed}</small>}{" "}
                {face.id === person.face_id && (
                  <small>{text.isMainPicture}</small>
                )}
              </label>
              <Link
                to={`/photos/${String(face.photo_id)}`}
                state={FROM_LIST}
                aria-label={text.photoOfFace(
                  pagesBefore.length * FACES_ON_A_PAGE + index + 1,
                )}
              >
                {text.photoOf}
              </Link>
            </li>
          ))}
        </ul>
        <Pages
          label={text.facePages}
          number={pagesBefore.length + 1}
          total={Math.max(
            pagesBefore.length + 1,
            Math.ceil(person.faces / FACES_ON_A_PAGE),
          )}
          hasOlder={faces.has_older}
          newer={text.newerFaces}
          older={text.olderFaces}
          onNewer={() => {
            setPagesBefore(pagesBefore.slice(0, -1));
          }}
          onOlder={() => {
            const last = faces.faces.at(-1);
            // Not twice, when someone clicks again before the page has changed.
            if (last && last.id !== pagesBefore.at(-1))
              setPagesBefore([...pagesBefore, last.id]);
          }}
        />
      </section>
      {dialog === "rename" && (
        <Dialog title={text.renameTitle(name)} onClose={closeDialog}>
          <Form
            button={text.rename}
            reasons={{}}
            onSend={(value) => {
              closeDialog();
              giveName(value("name"), person.face_id);
              return Promise.resolve();
            }}
            extraButton={<CancelButton onClick={closeDialog} />}
          >
            <Field
              label={text.name}
              name="name"
              autoComplete="off"
              maxLength={100}
              defaultValue={name}
            />
          </Form>
        </Dialog>
      )}
      {dialog === "merge" && (
        <MergeDialog
          name={name}
          people={others}
          onPeople={askBeforeMerging}
          onClose={closeDialog}
        />
      )}
      {dialog === "move" && (
        <Dialog title={text.moveTitle} onClose={closeDialog}>
          <NameForm
            label={text.name}
            button={text.move}
            people={others}
            onPerson={(other) => {
              closeDialog();
              moveTo(other);
            }}
            onName={(newName) => {
              closeDialog();
              moveToName(newName);
            }}
            extraButton={<CancelButton onClick={closeDialog} />}
          />
        </Dialog>
      )}
      {dialog === "delete" && (
        <Dialog title={text.deletePersonTitle(name)} onClose={closeDialog}>
          <Form
            button={text.deletePerson}
            reasons={{}}
            onSend={() => {
              closeDialog();
              void change(async () => {
                await deletePerson(id);
                showMessage(text.personDeleted(name));
                await navigate("/people");
                return "left";
              });
              return Promise.resolve();
            }}
            extraButton={<CancelButton onClick={closeDialog} />}
          >
            <p>{text.deletePersonExplanation(name)}</p>
          </Form>
        </Dialog>
      )}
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
