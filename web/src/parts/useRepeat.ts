import { useEffect } from "react";

const SECONDS_BETWEEN_LOOKS = 2;

/** Looks again and again while `active`, but never before the last look has ended. */
export function useRepeat(look: () => Promise<void>, active: boolean) {
  useEffect(() => {
    if (!active) return;
    let busy = false;
    const timer = setInterval(() => {
      if (busy) return;
      busy = true;
      void look().finally(() => {
        busy = false;
      });
    }, SECONDS_BETWEEN_LOOKS * 1000);
    return () => {
      clearInterval(timer);
    };
  }, [look, active]);
}
