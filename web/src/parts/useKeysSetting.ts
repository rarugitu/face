import { useState } from "react";

const KEYS_SETTING = "face-single-keys";

/** Single keys get in the way of some people, such as those who control the computer by voice. */
export function useKeysSetting() {
  const [on, setOn] = useState(
    () => localStorage.getItem(KEYS_SETTING) !== "off",
  );
  function change(next: boolean) {
    localStorage.setItem(KEYS_SETTING, next ? "on" : "off");
    setOn(next);
  }
  return [on, change] as const;
}
