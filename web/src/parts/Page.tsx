import { type ReactNode, useLayoutEffect, useRef } from "react";
import { type Language, text } from "../text";
import { useLanguage } from "./useLanguage";

/** A page with its title. Screen readers and the keyboard start at the title of each new page. */
export function Page(props: { title: string; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);
  const language = useLanguage();
  const focusedIn = useRef<Language>(undefined);

  // Together with drawing the title, so that no key gets lost in between.
  useLayoutEffect(() => {
    document.title = text.pageTitle(props.title);
    // The same page in another language is not a new one.
    const isNew = [undefined, language].includes(focusedIn.current);
    focusedIn.current = language;
    if (isNew) heading.current?.focus();
  }, [props.title, language]);

  return (
    <>
      <h1 ref={heading} tabIndex={-1}>
        {props.title}
      </h1>
      {props.children}
    </>
  );
}
