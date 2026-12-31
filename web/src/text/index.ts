import { en } from "./en";
import { pl } from "./pl";
import type { Texts } from "./texts";

/** Each language by its own name, so that people find theirs whatever the page is in. */
export const LANGUAGES = { pl: "Polski", en: "English" } as const;
export type Language = keyof typeof LANGUAGES;

const TEXTS: Record<Language, Texts> = { pl, en };
const SETTING = "face-language";

const isLanguage = (code: string | null | undefined): code is Language =>
  !!code && Object.hasOwn(LANGUAGES, code);

/** What someone chose in this browser before. Browsers can forbid pages to remember anything. */
function readChosen(): Language | undefined {
  try {
    const code = localStorage.getItem(SETTING);
    return isLanguage(code) ? code : undefined;
  } catch {
    return undefined;
  }
}

/** The first language of the browser that there is, such as pl for pl-PL. Otherwise English. */
export function languageOfBrowser(
  wanted: readonly string[] = navigator.languages,
): Language {
  return (
    wanted
      .map((name) => name.toLowerCase().split("-")[0])
      .find((code) => isLanguage(code)) ?? "en"
  );
}

/**
 * The language of the page, and every text a user can see. Both change when someone chooses another
 * language. So read them while drawing or when something happens, and never keep them in a constant.
 */
export let language: Language = readChosen() ?? languageOfBrowser();
export let text: Texts = TEXTS[language];
document.documentElement.lang = language;

const listeners = new Set<() => void>();

/** Calls `listener` after each change of the language. Returns a way to stop that. */
export function onLanguage(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Changes the language at once, without remembering it. */
export function showIn(next: Language) {
  language = next;
  text = TEXTS[next];
  document.documentElement.lang = next;
  for (const listener of listeners) listener();
}

/** Changes the language at once. This browser remembers it. */
export function chooseLanguage(next: Language) {
  try {
    localStorage.setItem(SETTING, next);
  } catch {
    // It still counts until the page is closed.
  }
  showIn(next);
}
