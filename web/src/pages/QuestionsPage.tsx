import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useOutletContext } from "react-router";
import {
  type AnswerKind,
  faceAddress,
  getFace,
  type Question,
  RequestFailed,
} from "../api";
import { SomeoneElse } from "../parts/SomeoneElse";
import { Page } from "../parts/Page";
import { PhotoViewer } from "../parts/PhotoViewer";
import { useKeys } from "../parts/useKeys";
import { useLanguage } from "../parts/useLanguage";
import { useMessage } from "../parts/useMessage";
import { useQuestions } from "../parts/useQuestions";
import { linkId } from "../parts/useViewer";
import { text } from "../text";

const ANSWERS: AnswerKind[] = ["yes", "no", "not sure"];
const LOAD_AHEAD = 3;
/** Nobody can see a new face and judge it faster than this. A second press comes from a shaky hand. */
const TOO_FAST_MS = 350;

const KEYS_SETTING = "face-single-keys";

/** Single keys get in the way of some people, such as those who control the computer by voice. */
function useKeysSetting() {
  const [on, setOn] = useState(
    () => localStorage.getItem(KEYS_SETTING) !== "off",
  );
  function change(next: boolean) {
    localStorage.setItem(KEYS_SETTING, next ? "on" : "off");
    setOn(next);
  }
  return [on, change] as const;
}

/** Loads the pictures of the next questions, so that they appear at once. */
function useLoadAhead(questions: Question[]) {
  const pictures = useRef<HTMLImageElement[]>([]);
  useEffect(() => {
    pictures.current = questions
      .slice(1, 1 + LOAD_AHEAD)
      .flatMap((question) => [question.face_id, ...question.examples])
      .map((face) => {
        const picture = new Image();
        picture.src = faceAddress(face);
        return picture;
      });
  }, [questions]);
}

function ComparedFaces(props: { question: Question; onSeen: () => void }) {
  const { face_id, person, examples } = props.question;
  return (
    <div className="compared-faces">
      <img
        className="asked"
        src={faceAddress(face_id)}
        alt={text.askedFace}
        onLoad={props.onSeen}
        onError={props.onSeen}
      />
      {examples.length > 0 && (
        <section>
          <h3>{text.confirmedFaces(person.name)}</h3>
          <ul>
            {examples.map((face, index) => (
              <li key={face}>
                <img
                  src={faceAddress(face)}
                  alt={text.confirmedFace(person.name, index + 1)}
                />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** The photo or movie that the face in question is from. */
interface WholePhoto {
  /** As the question calls it. */
  asked: number;
  /** In the photo that lists show. Another one when the first is in a copy. */
  face: number;
  photo: number;
  /** Only in a movie: the moment to show. */
  moment: { at: number; face: number } | undefined;
  isOpen: boolean;
}

const momentOf = (face: { id: number; seen_from_ms: number | null }) =>
  face.seen_from_ms === null
    ? undefined
    : { at: face.seen_from_ms, face: face.id };

function ActionButton(props: {
  id?: string | undefined;
  label: string;
  letter: string;
  showLetter: boolean;
  disabled: boolean;
  onPress: () => void;
}) {
  const { letter, showLetter } = props;
  return (
    <button
      id={props.id}
      type="button"
      aria-disabled={props.disabled}
      aria-keyshortcuts={showLetter ? letter : undefined}
      onClick={props.onPress}
      onKeyDown={(event) => {
        // Holding Enter must not answer one question after another.
        if (event.repeat) event.preventDefault();
      }}
    >
      {props.label}
      {showLetter && <kbd aria-hidden>{letter}</kbd>}
    </button>
  );
}

/** Asks about one doubtful face at a time. */
export function QuestionsPage(props: { onLoggedOut: () => void }) {
  const onCount = useOutletContext<(open: number) => void>();
  const { view, answer, named, undo, look } = useQuestions(
    props.onLoggedOut,
    onCount,
  );
  // The number is another one each time someone asks for the dialog.
  const [other, setOther] = useState<{ question: Question; number: number }>();
  const askWho = useCallback((about: Question | undefined) => {
    if (!about) return;
    setOther((last) => ({ question: about, number: (last?.number ?? 0) + 1 }));
  }, []);
  const [whole, setWhole] = useState<WholePhoto>();
  const showMessage = useMessage();
  const { onLoggedOut } = props;
  const showWhole = useCallback(
    async (about: Question | undefined) => {
      if (!about) return;
      try {
        const { id, photo_id, seen_from_ms } = await getFace(about.face_id);
        setWhole({
          asked: about.face_id,
          face: id,
          photo: photo_id,
          moment: momentOf({ id, seen_from_ms }),
          isOpen: true,
        });
      } catch (error) {
        if (!(error instanceof RequestFailed)) throw error;
        if (error.status === 401) onLoggedOut();
        else if (error.status === 404) {
          showMessage(text.faceGone);
          look();
        } else showMessage(text.serverProblem);
      }
    },
    [look, onLoggedOut, showMessage],
  );
  const [withKeys, setWithKeys] = useKeysSetting();
  const seen = useRef<{ turn: number; at: number }>(undefined);
  const lastUndo = useRef(-Infinity);
  const status = useRef<HTMLDivElement>(null);
  const { turn, canUndo } = view;
  const [question] = view.questions;
  useLoadAhead(view.questions);

  const act = useMemo(() => {
    /** Only answers the question that is on the screen, and only once someone could see it. */
    function give(kind: AnswerKind) {
      if (seen.current?.turn !== turn) return;
      if (performance.now() - seen.current.at < TOO_FAST_MS) return;
      answer(kind, turn);
    }
    function takeBack() {
      const now = performance.now();
      if (!canUndo || now - lastUndo.current < TOO_FAST_MS) return;
      lastUndo.current = now;
      undo();
    }
    return { give, takeBack };
  }, [answer, canUndo, turn, undo]);

  useLanguage(); // each one has other keys
  const letters = text.keys;
  const keys = useMemo(
    () =>
      withKeys
        ? {
            ...Object.fromEntries(
              ANSWERS.map((kind) => [
                letters[kind],
                () => {
                  act.give(kind);
                },
              ]),
            ),
            [letters.someoneElse]: () => {
              askWho(question);
            },
            [letters.wholePhoto]: () => {
              void showWhole(question);
            },
            [letters.undo]: act.takeBack,
          }
        : {},
    [act, askWho, letters, question, showWhole, withKeys],
  );
  useKeys(keys);

  // The buttons stay while the next question is on its way, so that they keep the focus.
  const hasButtons = !!question || (view.state === "ready" && view.busy);
  useEffect(() => {
    // The focus was on a button that has just disappeared.
    if (!hasButtons && document.activeElement === document.body)
      status.current?.focus({ preventScroll: true });
  }, [hasButtons]);

  // An answer can arrive, or the question can close, while the server looks for the photo.
  const shownWhole = whole?.asked === question?.face_id ? whole : undefined;

  let last = "";
  if (view.last === "undone") last = text.answerUndone;
  else if (view.last === "closed") last = text.questionClosed;
  else if (view.last && typeof view.last === "object")
    last = text.yourAnswerWas(view.last.name);
  else if (view.last) last = text.yourAnswer[view.last];

  return (
    <Page title={text.questions}>
      {view.state === "problem" && (
        <>
          <p className="problem" role="alert">
            {text.serverProblem}
          </p>
          <button type="button" onClick={look}>
            {text.tryAgain}
          </button>
        </>
      )}
      {/* Always present, and read aloud as a whole whenever the question changes. */}
      <div role="status" className="question" tabIndex={-1} ref={status}>
        {view.state !== "problem" && (
          // The key makes two questions about the same person two different things to read.
          <div key={turn}>
            <p className="last">{last}</p>
            {question ? (
              <h2>{text.isThis(question.person.name)}</h2>
            ) : (
              <p>{view.busy ? text.loading : text.noQuestions}</p>
            )}
          </div>
        )}
      </div>
      {question && (
        <ComparedFaces
          key={turn}
          question={question}
          onSeen={() => {
            seen.current = { turn, at: performance.now() };
          }}
        />
      )}
      {(hasButtons || canUndo) && view.state !== "problem" && (
        <div className="buttons">
          {hasButtons &&
            ANSWERS.map((kind) => (
              <ActionButton
                key={kind}
                label={text.answers[kind]}
                letter={text.keys[kind]}
                showLetter={withKeys}
                disabled={!question}
                onPress={() => {
                  act.give(kind);
                }}
              />
            ))}
          {hasButtons && (
            <ActionButton
              label={text.someoneElse}
              letter={text.keys.someoneElse}
              showLetter={withKeys}
              disabled={!question}
              onPress={() => {
                askWho(question);
              }}
            />
          )}
          {hasButtons && (
            <ActionButton
              // The viewer gives the focus back to this.
              id={shownWhole && linkId(shownWhole.photo)}
              label={text.wholePhoto}
              letter={text.keys.wholePhoto}
              showLetter={withKeys}
              disabled={!question}
              onPress={() => {
                void showWhole(question);
              }}
            />
          )}
          <ActionButton
            label={text.undo}
            letter={text.keys.undo}
            showLetter={withKeys}
            disabled={!canUndo}
            onPress={act.takeBack}
          />
        </div>
      )}
      {question && (
        <>
          <p>{text.openQuestions(view.open)}</p>
          <label className="choice">
            <input
              type="checkbox"
              checked={withKeys}
              onChange={(event) => {
                setWithKeys(event.target.checked);
              }}
            />
            {text.useKeys}
          </label>
        </>
      )}
      {question && shownWhole?.isOpen && (
        <PhotoViewer
          id={shownWhole.photo}
          previous={null}
          next={null}
          asked={{
            id: shownWhole.face,
            label: text.maybe(question.person.name),
          }}
          moment={{
            at: shownWhole.moment?.at,
            face: shownWhole.moment?.face,
            onChoose: (face) => {
              const moment = face ? momentOf(face) : undefined;
              setWhole({ ...shownWhole, moment });
            },
          }}
          faceActions={(face) =>
            face.id === shownWhole.face && <small>{text.askedFace}</small>
          }
          onMove={(photo) => {
            setWhole({ ...shownWhole, photo });
          }}
          onClose={() => {
            setWhole({ ...shownWhole, isOpen: false });
          }}
          onLoggedOut={onLoggedOut}
        />
      )}
      {other && (
        <SomeoneElse
          key={`other ${String(other.number)}`}
          question={other.question}
          onNamed={named}
          onGone={look}
          onLoggedOut={props.onLoggedOut}
        />
      )}
    </Page>
  );
}
