import { useEffect, useRef, useState } from "react";
import { RequestFailed } from "../api";
import { text } from "../text/en";
import { useMessage } from "./useMessage";

function explain(error: RequestFailed): string {
  if (error.status === 404) return text.changedMeanwhile;
  if (error.status === 409) return text.groupCannotBeEmpty;
  if (error.status === 422) return text.nameRefused;
  return text.serverProblem;
}

/**
 * Gives a function that changes people, one change at a time, and then looks at everything again,
 * because moving one face can pull others along. It says why a change did not work.
 */
export function useChange(
  onLoggedOut: () => void,
  /** `gone` means that a person or face from the screen no longer exists. */
  lookAgain: (gone: boolean) => Promise<void>,
) {
  const [busy, setBusy] = useState(false);
  const working = useRef(false);
  const showMessage = useMessage();
  // A change can take a moment, and the page to look at can be another one when it ends.
  const newestLookAgain = useRef(lookAgain);
  useEffect(() => {
    newestLookAgain.current = lookAgain;
  });

  /** `act` returns "left" when it has opened another page, so that there is nothing to look at. */
  async function change(act: () => Promise<"left" | undefined>) {
    if (working.current) return;
    working.current = true;
    setBusy(true);
    let gone = false;
    try {
      if ((await act()) === "left") return;
    } catch (error) {
      if (!(error instanceof RequestFailed)) throw error;
      if (error.status === 401) {
        onLoggedOut();
        return;
      }
      gone = error.status === 404;
      showMessage(explain(error));
    } finally {
      working.current = false;
      setBusy(false);
    }
    await newestLookAgain.current(gone);
  }
  return { busy, change };
}
