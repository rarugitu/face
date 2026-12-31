import { chooseLanguage, type Language, LANGUAGES, text } from "../text";
import { useLanguage } from "./useLanguage";

const CODES = Object.keys(LANGUAGES) as Language[];

/** For everyone, also without a login. The browser remembers it, and not the account. */
export function LanguageChoice() {
  const current = useLanguage();
  return (
    <div className="languages" role="group" aria-label={text.language}>
      {CODES.map((code) => (
        <button
          key={code}
          type="button"
          lang={code}
          aria-current={code === current}
          onClick={() => {
            chooseLanguage(code);
          }}
        >
          {LANGUAGES[code]}
        </button>
      ))}
    </div>
  );
}
