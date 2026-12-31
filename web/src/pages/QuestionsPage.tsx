import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useOutletContext } from "react-router";
import { type AnswerKind, faceAddress, type Question } from "../api";
import { SomeoneElse } from "../parts/SomeoneElse";
import { Page } from "../parts/Page";
import { useKeys } from "../parts/useKeys";
import { useLanguage } from "../parts/useLanguage";
import { useQuestions } from "../parts/useQuestions";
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

function ActionButton(props: {
  label: string;
  letter: string;
  showLetter: boolean;
  disabled: boolean;
  onPress: () => void;
}) {
  const { letter, showLetter } = props;
  return (
    <button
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
            [letters.undo]: act.takeBack,
          }
        : {},
    [act, askWho, letters, question, withKeys],
  );
  useKeys(keys);

  // The buttons stay while the next question is on its way, so that they keep the focus.
  const hasButtons = !!question || (view.state === "ready" && view.busy);
  useEffect(() => {
    // The focus was on a button that has just disappeared.
    if (!hasButtons && document.activeElement === document.body)
      status.current?.focus({ preventScroll: true });
  }, [hasButtons]);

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
