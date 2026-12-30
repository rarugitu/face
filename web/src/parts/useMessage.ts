import { createContext, useContext } from "react";

export const ShowMessage = createContext<(message: string) => void>(() => {
  throw new Error("Messages is missing around this component");
});

/** Gives a function that shows a short message, such as after saving something. */
export function useMessage() {
  return useContext(ShowMessage);
}
