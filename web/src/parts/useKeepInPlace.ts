import { type RefObject, useLayoutEffect, useRef } from "react";

/**
 * Keeps an element where it is on the screen when something above it grows or shrinks, as long as
 * someone is working in it. Not every browser does this by itself. While the focus is in `unless`,
 * the page does not move, because that is where someone is looking.
 */
export function useKeepInPlace(
  element: RefObject<HTMLElement | null>,
  unless?: RefObject<HTMLElement | null>,
) {
  const before = useRef<number>(undefined);
  useLayoutEffect(() => {
    const now = element.current?.offsetTop;
    const moved = (now ?? 0) - (before.current ?? now ?? 0);
    const inUse =
      !!element.current?.contains(document.activeElement) ||
      (element.current?.getBoundingClientRect().top ?? 0) < moved;
    const isElsewhere =
      !!unless?.current && unless.current === document.activeElement;
    if (moved !== 0 && inUse && !isElsewhere) window.scrollBy(0, moved);
    before.current = now;
  });
}
