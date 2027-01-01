import { useCallback, useEffect, useRef, useState } from "react";
import { RequestFailed } from "../api";

/**
 * Asks the server for what a page shows, and again when `look` is called. What was there before
 * stays until the next answer. `ask` must stay the same function for as long as it asks for the
 * same.
 */
export function useAnswer<Given>(
  ask: () => Promise<Given>,
  onLoggedOut: () => void,
) {
  const [answer, setAnswer] = useState<{
    ask: () => Promise<Given>;
    given: Given;
  }>();
  /** `gone` means that there is nothing at this address. */
  const [problem, setProblem] = useState<"failed" | "gone">();
  const newest = useRef(0);

  const look = useCallback(async () => {
    const number = ++newest.current;
    try {
      const given = await ask();
      if (number !== newest.current) return; // a later look knows better
      setAnswer({ ask, given });
      setProblem(undefined);
    } catch (error) {
      if (number !== newest.current) return;
      const status = error instanceof RequestFailed ? error.status : 0;
      if (status === 401) onLoggedOut();
      // 422 is what the server says to an address that makes no sense.
      else setProblem([404, 422].includes(status) ? "gone" : "failed");
    }
  }, [ask, onLoggedOut]);
  useEffect(() => {
    void Promise.resolve().then(look);
  }, [look]);

  return {
    given: answer?.given,
    problem,
    look,
    /** What is there is about something else, such as the page before. */
    isOld: answer !== undefined && answer.ask !== ask,
  };
}
