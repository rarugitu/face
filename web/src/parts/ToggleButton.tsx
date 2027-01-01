/** A button that stays pressed. Pressing it again takes that back. */
export function ToggleButton(props: {
  label: string;
  /** Says more than the label, and starts with it. */
  name?: string;
  pressed: boolean;
  /** Never disabled for real, because that would take the keyboard away from it. */
  busy: boolean;
  letter?: string | undefined;
  onPress: () => void;
}) {
  return (
    <button
      type="button"
      className="toggle"
      aria-label={props.name}
      aria-pressed={props.pressed}
      aria-disabled={props.busy}
      aria-keyshortcuts={props.letter}
      onClick={() => {
        if (!props.busy) props.onPress();
      }}
      onKeyDown={(event) => {
        // Holding Enter must not go back and forth.
        if (event.repeat) event.preventDefault();
      }}
    >
      {props.label}
      {props.letter && (
        <kbd aria-hidden className="for-keys">
          {props.letter}
        </kbd>
      )}
    </button>
  );
}
