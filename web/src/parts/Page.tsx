import { type ReactNode, useEffect, useRef } from "react";
import { text } from "../text/en";

/** A page with its title. Screen readers and the keyboard start at the title of each new page. */
export function Page(props: { title: string; children: ReactNode }) {
  const heading = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    document.title = text.pageTitle(props.title);
    heading.current?.focus();
  }, [props.title]);

  return (
    <>
      <h1 ref={heading} tabIndex={-1}>
        {props.title}
      </h1>
      {props.children}
    </>
  );
}
