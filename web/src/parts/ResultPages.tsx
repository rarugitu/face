import { text } from "../text";

export const PHOTOS_ON_A_PAGE = 60; // what the server gives

/** Goes through the pages of a search, which only know the page that follows. */
export function ResultPages(props: {
  isFirst: boolean;
  /** Without knowing the page before this one, there is only a way to the first. */
  isKnown: boolean;
  isLast: boolean;
  onNewer: () => void;
  onOlder: () => void;
  /** What the buttons say. The usual words assume the newest photos come first. */
  back?: string;
  forward?: string;
}) {
  const { isFirst, isLast } = props;
  if (isFirst && isLast) return null;
  return (
    <nav className="pages" aria-label={text.photoPages}>
      {/* Never disabled for real, because that would take the keyboard away from them. */}
      <button
        type="button"
        aria-disabled={isFirst}
        onClick={() => {
          if (!isFirst) props.onNewer();
        }}
      >
        {props.isKnown ? (props.back ?? text.newerPhotos) : text.firstPage}
      </button>
      <button
        type="button"
        aria-disabled={isLast}
        onClick={() => {
          if (!isLast) props.onOlder();
        }}
      >
        {props.forward ?? text.olderPhotos}
      </button>
    </nav>
  );
}
