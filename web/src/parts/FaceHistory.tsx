import { useCallback, useEffect, useRef, useState } from "react";
import {
  type AnswerKind,
  type FaceHistory as History,
  getHistory,
  type HistoryAction,
  RequestFailed,
  undoAction,
} from "../api";
import { language, text } from "../text";
import { Dialog } from "./Dialog";

const timeOf = (at: string) =>
  new Date(at).toLocaleString(language, {
    dateStyle: "medium",
    timeStyle: "short",
  });

function describe(action: HistoryAction): string {
  const names = (kind: AnswerKind) =>
    action.said
      .filter((said) => said.answer === kind)
      .map((said) => said.person.name ?? text.someoneWithoutName);
  return text.whatWasSaid(action, names("yes"), names("no"), names("not sure"));
}

/** Who named or corrected a face and when, and a way to undo that. Opens on top of the photo. */
export function FaceHistory(props: { face: number; onChange: () => void }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button
        type="button"
        onClick={() => {
          setOpen(true);
        }}
      >
        {text.faceHistory}
      </button>
      {open && (
        <HistoryDialog
          {...props}
          onClose={() => {
            setOpen(false);
          }}
        />
      )}
    </>
  );
}

function HistoryDialog(props: {
  face: number;
  onChange: () => void;
  onClose: () => void;
}) {
  const { face, onChange, onClose } = props;
  const [history, setHistory] = useState<History>();
  const [problem, setProblem] = useState<string>();
  const working = useRef(false);
  const now = useRef<HTMLParagraphElement>(null);

  const explain = useCallback(
    (error: unknown) => {
      if (!(error instanceof RequestFailed)) throw error;
      // The photo behind this notices by itself that the login has ended, or that it is gone.
      if ([401, 404].includes(error.status)) onChange();
      const isOld = [403, 404].includes(error.status);
      setProblem(isOld ? text.historyGone : text.serverProblem);
    },
    [onChange],
  );
  const newestExplain = useRef(explain);
  useEffect(() => {
    newestExplain.current = explain;
  }, [explain]);

  useEffect(() => {
    let current = true;
    getHistory(face).then(
      (found) => {
        if (current) setHistory(found);
      },
      (error: unknown) => {
        if (current) newestExplain.current(error);
      },
    );
    return () => {
      current = false;
    };
  }, [face]);

  async function undo(action: HistoryAction) {
    if (working.current) return;
    working.current = true;
    setProblem(undefined);
    try {
      setHistory(await undoAction(face, action));
      now.current?.focus(); // the button is about to disappear, and this says what is true now
      onChange();
    } catch (error) {
      explain(error);
    } finally {
      working.current = false;
    }
  }

  const actions = history?.actions ?? [];
  return (
    <Dialog title={text.faceHistoryTitle} onClose={onClose}>
      <p role="status" ref={now} tabIndex={-1}>
        {history
          ? text.faceIsNow(history.person, history.confirmed)
          : !problem && text.loading}
      </p>
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
      {history && actions.length === 0 && <p>{text.noHistory}</p>}
      {actions.length > 0 && (
        <ul className="history">
          {actions.map((action) => {
            const what = describe(action);
            return (
              <li key={action.said[0]?.answer_id}>
                {what}
                <small>{timeOf(action.at)}</small>
                {action.undone && (
                  <small>
                    {text.undoneBy(action.undone, timeOf(action.undone.at))}
                  </small>
                )}
                {!action.undone && !action.counts && (
                  <small>{text.newerCounts}</small>
                )}
                {action.may_undo && (
                  <button
                    type="button"
                    aria-label={text.undoWhat(what)}
                    onClick={() => void undo(action)}
                  >
                    {text.undo}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {actions.some((action) => action.may_undo) && (
        <p>{text.undoExplanation}</p>
      )}
      {actions.some((action) => !action.undone && !action.may_undo) && (
        <p>{text.undoOnlyOwn}</p>
      )}
      <button type="button" onClick={onClose}>
        {text.close}
      </button>
    </Dialog>
  );
}
