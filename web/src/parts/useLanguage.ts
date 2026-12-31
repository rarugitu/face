import { useSyncExternalStore } from "react";
import { language, onLanguage } from "../text";

/** The language of the page. Whatever uses this is drawn again when the language changes. */
export function useLanguage() {
  return useSyncExternalStore(onLanguage, () => language);
}
