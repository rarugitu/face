import { type ReactNode, useId, useLayoutEffect, useRef } from "react";

/**
 * A window on top of the page. Show it by rendering it, and stop rendering it in `onClose`.
 * The browser keeps the keyboard inside, closes it with Escape, and returns to where the user was.
 */
export function Dialog(props: {
  title: string;
  onClose: () => void;
  children: ReactNode;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const title = useId();

  // Not useEffect, which cleans up only after the dialog has left the page. The browser then does
  // not return to where the user was.
  useLayoutEffect(() => {
    const element = dialog.current;
    element?.showModal();
    return () => element?.close();
  }, []);

  return (
    <dialog
      ref={dialog}
      aria-labelledby={title}
      onClose={() => {
        if (!dialog.current?.open) props.onClose();
      }}
    >
      <h2 id={title}>{props.title}</h2>
      {props.children}
    </dialog>
  );
}
