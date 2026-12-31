import { type ReactNode, useCallback, useMemo, useRef, useState } from "react";
import { RequestFailed, undoAnswers } from "../api";
import { text } from "../text/en";
import { Messaging, type ShowMessage } from "./useMessage";

/**
 * Shows the newest message until the user closes it, so that nobody has to read in a hurry. It can
 * offer to undo what it is about, also after going to another page.
 */
export function Messages(props: { children: ReactNode }) {
  const [message, setMessage] = useState<{
    says: string;
    answers: number[];
  }>();
  const [undone, setUndone] = useState(0);
  const undoing = useRef(false);
  const status = useRef<HTMLDivElement>(null);

  const show = useCallback<ShowMessage>((says, answers = []) => {
    setMessage({ says, answers });
  }, []);
  const messaging = useMemo(() => ({ show, undone }), [show, undone]);

  async function undo() {
    if (!message || undoing.current) return;
    undoing.current = true;
    let next = { says: text.undone, answers: [] as number[] };
    try {
      await undoAnswers(message.answers);
      setUndone((before) => before + 1);
    } catch (error) {
      if (!(error instanceof RequestFailed)) throw error;
      next =
        error.status === 404
          ? { says: text.cannotUndo, answers: [] }
          : { says: text.serverProblem, answers: message.answers };
    } finally {
      undoing.current = false;
    }
    // Something else may have happened meanwhile, and its message is newer.
    setMessage((shown) => (shown === message ? next : shown));
    // The button that was pressed disappears.
    if (next.answers.length === 0) status.current?.focus();
  }

  return (
    <Messaging value={messaging}>
      {props.children}
      <div className="messages">
        {/* Always present, because screen readers only notice changes inside it. */}
        <div role="status" tabIndex={-1} ref={status}>
          {message?.says}
        </div>
        {message && message.answers.length > 0 && (
          <button type="button" onClick={() => void undo()}>
            {text.undo}
          </button>
        )}
        {message && (
          <button
            type="button"
            onClick={() => {
              setMessage(undefined);
            }}
          >
            {text.close}
          </button>
        )}
      </div>
    </Messaging>
  );
}
