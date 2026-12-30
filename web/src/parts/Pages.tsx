import { text } from "../text/en";

/** Goes through the pages of a long list. */
export function Pages(props: {
  label: string;
  number: number;
  total: number;
  hasOlder: boolean;
  newer: string;
  older: string;
  onNewer: () => void;
  onOlder: () => void;
}) {
  const isFirst = props.number === 1;
  if (isFirst && !props.hasOlder) return null;
  return (
    <nav className="pages" aria-label={props.label}>
      {/* Never disabled for real, because that would take the keyboard away from them. */}
      <button
        type="button"
        aria-disabled={isFirst}
        onClick={() => {
          if (!isFirst) props.onNewer();
        }}
      >
        {props.newer}
      </button>
      <span role="status">{text.photoPage(props.number, props.total)}</span>
      <button
        type="button"
        aria-disabled={!props.hasOlder}
        onClick={() => {
          if (props.hasOlder) props.onOlder();
        }}
      >
        {props.older}
      </button>
    </nav>
  );
}
