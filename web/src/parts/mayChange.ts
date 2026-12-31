import { createContext, useContext } from "react";

/** False for visitors without a login. They can look at everything, but change nothing. */
export const MayChange = createContext(true);

export const useMayChange = () => useContext(MayChange);
