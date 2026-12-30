import { useLayoutEffect } from "react";

const TEXT_FIELDS =
  "input:not([type=checkbox], [type=radio], [type=button]), textarea, select, [contenteditable]";

/** Single keys that do something anywhere on the page, except where they could mean something else. */
export function useKeys(keys: Record<string, () => void>) {
  // Before the browser draws, so that a key never meets the keys of the page as it was before.
  useLayoutEffect(() => {
    function press(event: KeyboardEvent) {
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      if (event.repeat || event.isComposing || event.defaultPrevented) return;
      if (event.target instanceof Element && event.target.closest(TEXT_FIELDS))
        return;
      if (document.querySelector("dialog[open]")) return;
      const act = keys[event.key.toUpperCase()];
      if (!act) return;
      event.preventDefault();
      act();
    }
    window.addEventListener("keydown", press);
    return () => {
      window.removeEventListener("keydown", press);
    };
  }, [keys]);
}
