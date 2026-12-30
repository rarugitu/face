import { type RefObject, useLayoutEffect, useRef } from "react";

/**
 * Keeps an element where it is on the screen when something above it grows or shrinks, as long as
 * someone is working in it. Not every browser does this by itself.
 */
export function useKeepInPlace(element: RefObject<HTMLElement | null>) {
  const before = useRef<number>(undefined);
  useLayoutEffect(() => {
    const now = element.current?.offsetTop;
    const moved = (now ?? 0) - (before.current ?? now ?? 0);
    const inUse =
      !!element.current?.contains(document.activeElement) ||
      (element.current?.getBoundingClientRect().top ?? 0) < moved;
    if (moved !== 0 && inUse) window.scrollBy(0, moved);
    before.current = now;
  });
}
