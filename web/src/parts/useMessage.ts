import { createContext, useContext } from "react";

/** `answers` are those that the server has stored for what the message says. They can be undone. */
export type ShowMessage = (message: string, answers?: number[]) => void;

export const Messaging = createContext<{
  show: ShowMessage;
  /** How often someone has used Undo in a message. */
  undone: number;
}>({
  show: () => {
    throw new Error("Messages is missing around this component");
  },
  undone: 0,
});

/** Gives a function that shows a short message, such as after saving something. */
export function useMessage() {
  return useContext(Messaging).show;
}

/** A new number each time a message has undone something. Pages that show people look again then. */
export function useUndone() {
  return useContext(Messaging).undone;
}
