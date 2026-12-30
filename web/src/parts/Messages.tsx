import { type ReactNode, useState } from "react";
import { text } from "../text/en";
import { ShowMessage } from "./useMessage";

/** Shows the newest message until the user closes it, so that nobody has to read in a hurry. */
export function Messages(props: { children: ReactNode }) {
  const [message, setMessage] = useState<string>();
  return (
    <ShowMessage value={setMessage}>
      {props.children}
      <div className="messages">
        {/* Always present, because screen readers only notice changes inside it. */}
        <div role="status">{message}</div>
        {message && (
          <button
            type="button"
            onClick={() => {
              setMessage(undefined);
            }}
          >
            {text.close}
          </button>
        )}
      </div>
    </ShowMessage>
  );
}
