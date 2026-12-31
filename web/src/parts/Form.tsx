import { type ReactNode, type SyntheticEvent, useId, useState } from "react";
import { RequestFailed } from "../api";
import { text } from "../text";

export function Field(props: {
  label: string;
  name: string;
  autoComplete: string;
  type?: "text" | "password";
  hint?: string;
  minLength?: number;
  maxLength?: number;
  defaultValue?: string;
}) {
  const id = useId();
  const { label, hint, type = "text", ...input } = props;
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type={type}
        required
        aria-describedby={hint ? `${id}-hint` : undefined}
        {...input}
      />
      {hint && <small id={`${id}-hint`}>{hint}</small>}
    </div>
  );
}

/** A problem that the form itself notices. Its message is shown to the user. */
export class FormProblem extends Error {}

function explain(error: unknown, reasons: Record<number, string>): string {
  if (error instanceof FormProblem) return error.message;
  if (error instanceof RequestFailed) {
    if (error.status === 429) return text.tooManyAttempts(error.wait);
    return reasons[error.status] ?? text.serverProblem;
  }
  throw error;
}

/** Sends its fields to `onSend`, and explains what went wrong when that fails. */
export function Form(props: {
  button: string;
  /** What each HTTP status means here. */
  reasons: Record<number, string>;
  onSend: (value: (field: string) => string) => Promise<void>;
  children: ReactNode;
  extraButton?: ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  // Not its text, because the language can change.
  const [problem, setProblem] =
    useState<(reasons: Record<number, string>) => string>();

  async function send(form: HTMLFormElement) {
    const fields = new FormData(form);
    setBusy(true);
    setProblem(undefined);
    try {
      await props.onSend((field) => {
        const value = fields.get(field);
        return typeof value === "string" ? value : "";
      });
    } catch (error) {
      explain(error, props.reasons); // throws what nobody expects
      setProblem(
        () => (reasons: Record<number, string>) => explain(error, reasons),
      );
    } finally {
      setBusy(false);
    }
  }

  function submit(event: SyntheticEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!busy) void send(event.currentTarget);
  }

  return (
    <form onSubmit={submit} aria-busy={busy}>
      {props.children}
      {problem && (
        <p className="problem" role="alert">
          {problem(props.reasons)}
        </p>
      )}
      <div className="buttons">
        <button type="submit" className="main">
          {props.button}
        </button>
        {props.extraButton}
      </div>
    </form>
  );
}
