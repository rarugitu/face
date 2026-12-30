import { text } from "../text/en";

export const PHOTOS_ON_A_PAGE = 60; // what the server gives

/** Goes through the pages of a search, which only know the page that follows. */
export function ResultPages(props: {
  isFirst: boolean;
  /** Without knowing the page before this one, there is only a way to the first. */
  isKnown: boolean;
  isLast: boolean;
  onNewer: () => void;
  onOlder: () => void;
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
        {props.isKnown ? text.newerPhotos : text.firstPage}
      </button>
      <button
        type="button"
        aria-disabled={isLast}
        onClick={() => {
          if (!isLast) props.onOlder();
        }}
      >
        {text.olderPhotos}
      </button>
    </nav>
  );
}
