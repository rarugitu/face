import { type Ref, useState } from "react";
import { type FaceDetails, stillAddress } from "../api";
import { text } from "../text";
import { clockTime } from "./movieTimes";
import { Outlines } from "./Outlines";
import { PlayIcon } from "./PlayIcon";

/** The picture of a moment, with the face outlined. */
function Still(props: {
  movie: number;
  face: FaceDetails;
  at: number;
  name: string;
  label: string;
  outlines: boolean;
}) {
  const { face, at } = props;
  const [isLoaded, setIsLoaded] = useState(false);
  return (
    <>
      <img
        src={stillAddress(props.movie, at)}
        alt={text.stillOf(props.name, clockTime(at))}
        draggable={false}
        onLoad={() => {
          setIsLoaded(true);
        }}
      />
      {/* Not on the preview below it, where the face can be somewhere else. */}
      {props.outlines && isLoaded && (
        <Outlines faces={[face]} names={[props.label]} />
      )}
    </>
  );
}

/**
 * What lies on the preview of a movie while it does not play: the picture of a moment if there is
 * one, and a button that plays. Without `onPlay`, there is only its sign.
 */
export function MoviePicture(props: {
  still?: { movie: number; face: FaceDetails; name: string; label: string };
  outlines?: boolean;
  /** Where the button plays from, in thousandths of a second. */
  from?: number;
  button?: Ref<HTMLButtonElement>;
  onPlay?: () => void;
}) {
  const { still, outlines = false, from = 0, button, onPlay } = props;
  const at = still?.face.seen_at_ms ?? null;
  return (
    <>
      {still && at !== null && (
        <Still key={still.face.id} {...still} at={at} outlines={outlines} />
      )}
      {onPlay ? (
        <button
          ref={button}
          type="button"
          className={`play${from > 0 ? " timed" : ""}${still ? " corner" : ""}`}
          aria-label={from > 0 ? text.playFrom(clockTime(from)) : text.play}
          onClick={onPlay}
        >
          <PlayIcon />
          {from > 0 && clockTime(from)}
        </button>
      ) : (
        <span className="play">
          <PlayIcon />
        </span>
      )}
    </>
  );
}
