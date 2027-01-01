import {
  type ReactNode,
  useEffect,
  useEffectEvent,
  useId,
  useLayoutEffect,
  useRef,
  useState,
} from "react";
import {
  type FaceDetails,
  getOriginalProblem,
  getPhoto,
  type OriginalProblem,
  originalAddress,
  type PhotoDetails,
  RequestFailed,
} from "../api";
import { text } from "../text";
import { describePhoto, describeWithFaces } from "./describePhoto";
import type { Side } from "./gestures";
import { momentAt, peopleInMovie } from "./moments";
import { MovieMoments, nameInMovie } from "./MovieMoments";
import { MoviePicture } from "./MoviePicture";
import { MoviePlayer, type PlayerProblem, type Start } from "./MoviePlayer";
import { PhotoFacts } from "./PhotoFacts";
import { type AskedFace, PhotoPicture } from "./PhotoPicture";
import { ToggleButton } from "./ToggleButton";
import { type ChosenMoment, focusPhoto } from "./useViewer";
import "./viewer.css";

/** Why there is no full size, or why a movie does not play. */
type Problem = OriginalProblem | PlayerProblem | "cannotBeShown" | "off";

/** With these, there is no download either. */
const isWithoutOriginal = (problem: Problem): problem is OriginalProblem =>
  problem in text.originalProblems;

function describeProblem(problem: Problem, isMovie: boolean): string {
  if (isWithoutOriginal(problem))
    return (isMovie ? text.movieProblems : text.originalProblems)[problem];
  return {
    cannotBeShown: text.cannotBeShown,
    cannotBePlayed: text.cannotBePlayed,
    stopped: text.movieStopped,
    off: text.serverProblem,
  }[problem];
}

const STEP = 120; // pixels for each press of an arrow key in full size

const DIRECTIONS: Partial<Record<string, [number, number]>> = {
  ArrowLeft: [-1, 0],
  ArrowRight: [1, 0],
  ArrowUp: [0, -1],
  ArrowDown: [0, 1],
};

/** What the server said about one photo. */
interface Answer {
  id: number;
  photo?: PhotoDetails;
  problem?: string;
}

const REMEMBERED = 6; // photos: the open one, those beside it, and a few that were just open

const remember = (answers: Answer[], answer: Answer) =>
  [...answers.filter(({ id }) => id !== answer.id), answer].slice(-REMEMBERED);

const isLoggedOut = (error: unknown) =>
  error instanceof RequestFailed && error.status === 401;

function explain(error: unknown): string {
  // 422 is what the server says to an address that makes no sense.
  const isUnknown =
    error instanceof RequestFailed && [404, 422].includes(error.status);
  return isUnknown ? text.unknownPhoto : text.serverProblem;
}

/** Keys work everywhere in the viewer, except while typing and in a dialog on top of it. */
function useKeys(
  dialog: { current: HTMLDialogElement | null },
  onKey: (event: KeyboardEvent) => void,
) {
  // Before the browser draws, so that a key never meets the photo before this one.
  useLayoutEffect(() => {
    function listen(event: KeyboardEvent) {
      const { target } = event;
      if (event.defaultPrevented || !(target instanceof Element)) return;
      if (event.altKey || event.ctrlKey || event.metaKey || event.shiftKey)
        return;
      const inside = target.closest("dialog") === dialog.current;
      if (!inside && target !== document.body) return;
      if (target.closest("input, textarea, select")) return;
      // The browser has its own keys for a movie, such as the arrows for jumping.
      if (document.fullscreenElement) return;
      if (target.closest("video") && event.key !== "Escape") return;
      onKey(event);
    }
    document.addEventListener("keydown", listen);
    return () => {
      document.removeEventListener("keydown", listen);
    };
  });
}

/** What the page that lists the photos adds to the viewer, about the open photo. */
export interface ViewerExtra {
  buttons: {
    label: string;
    pressed: boolean;
    /** One capital letter. Without it, only the button works. */
    letter?: string | undefined;
    onPress: () => void;
  }[];
  /** While a change is on its way. */
  busy: boolean;
  /** What the letters do. */
  keysHint?: string | undefined;
  /** What has just happened, for screen readers. The buttons show it too. */
  says?: string | undefined;
  /** Why it did not work. */
  problem?: string | undefined;
}

/**
 * One photo on top of the page that lists it, which stays as it is. That page decides what comes
 * before and after: null is nothing, and undefined is not known yet. `useViewer` keeps the photo in
 * the address.
 */
export function PhotoViewer(props: {
  id: number;
  previous: number | null | undefined;
  next: number | null | undefined;
  onMove: (id: number) => void;
  onClose: () => void;
  onLoggedOut: () => void;
  /** The moment of a movie to show first. */
  moment?: ChosenMoment;
  /** The people that someone searched for. Their moments in a movie come first. */
  wanted?: number[];
  /** The face that someone is asked about. It stands out from the others. */
  asked?: AskedFace | undefined;
  /** What people can do with a face, shown next to its name. `onChange` looks at it again. */
  faceActions?: (face: FaceDetails, onChange: () => void) => ReactNode;
  extra?: ViewerExtra | undefined;
}) {
  const { id, extra, onMove, onClose, onLoggedOut } = props;
  const dialog = useRef<HTMLDialogElement>(null);
  const area = useRef<HTMLDivElement>(null);
  const side = useRef<HTMLElement>(null);
  const title = useId();
  const [answers, setAnswers] = useState<Answer[]>([]);
  // The page may need a moment to find out what is beside a photo, but this one is known.
  const [cameFrom, setCameFrom] = useState<{
    id: number;
    before: number;
    side: Side;
  }>();
  const [original, setOriginal] = useState<{
    id: number;
    problem: Problem | null;
  }>();
  const [attempt, setAttempt] = useState(0);
  const [outlines, setOutlines] = useState(true);
  // These hold the photo they belong to, so that the next photo starts fresh.
  const [fullId, setFullId] = useState<number>();
  const [loadedId, setLoadedId] = useState<number>();
  // A movie that someone comes back to must not go on by itself, so this forgets it at once.
  const [openId, setOpenId] = useState(id);
  const [playing, setPlaying] = useState<Start>();
  const [stoppedAt, setStoppedAt] = useState<number>();
  if (openId !== id) {
    setOpenId(id);
    setPlaying(undefined);
    setStoppedAt(undefined);
  }
  const playButton = useRef<HTMLButtonElement>(null);
  const lostPlayer = useRef(false);
  const starts = useRef(0); // how often someone has started a movie

  const beside = (known: number | null | undefined, side: Side) =>
    known === undefined && cameFrom?.id === id && cameFrom.side === side
      ? cameFrom.before
      : known;
  const previous = beside(props.previous, -1);
  const next = beside(props.next, 1);

  const answerFor = (photo: number) => answers.find((one) => one.id === photo);
  const { photo, problem } = answerFor(id) ?? {};
  const originalProblem = original?.id === id ? original.problem : null;
  const unavailable =
    originalProblem !== null && isWithoutOriginal(originalProblem);
  const full = fullId === id;
  const isMovie = photo?.kind === "movie";
  const people = isMovie ? peopleInMovie(photo.faces, props.wanted ?? []) : [];
  const { moment } = props;
  const chosen = momentAt(people, moment?.at, moment?.face);
  const playFrom = stoppedAt ?? chosen?.seen_from_ms ?? moment?.at ?? 0;
  const whoIsChosen = people.find(({ moments }) =>
    moments.some((face) => face === chosen),
  );

  const lastId = useRef(id);
  const shownCopy = useRef<number>(undefined);
  const ownTitle = useRef<string>(undefined);
  useEffect(() => {
    lastId.current = id;
    shownCopy.current = undefined;
  }, [id]);

  useEffect(() => {
    const element = dialog.current;
    const titleBefore = document.title;
    element?.showModal();
    return () => {
      element?.close();
      // A link to another page has already given that page its title.
      if (document.title === ownTitle.current) document.title = titleBefore;
      focusPhoto(lastId.current, shownCopy.current);
    };
  }, []);

  useEffect(() => {
    let current = true;
    getPhoto(id).then(
      (found) => {
        if (!current) return;
        setAnswers((before) => remember(before, { id, photo: found }));
        // Most lists have only the copy that is shown.
        if (!found.shown) shownCopy.current = found.copies[0]?.id;
        ownTitle.current = text.pageTitle(describePhoto(found));
        document.title = ownTitle.current;
      },
      (error: unknown) => {
        if (!current) return;
        if (isLoggedOut(error)) onLoggedOut();
        else
          setAnswers((before) =>
            remember(before, { id, problem: explain(error) }),
          );
      },
    );
    // Apart, because a disk that is off can answer slowly. Without an answer, trying shows it.
    getOriginalProblem(id).then(
      (found) => {
        if (!current) return;
        // The server cannot know what this browser has already failed to show.
        setOriginal((shown) =>
          found === null &&
          shown?.id === id &&
          shown.problem !== null &&
          !isWithoutOriginal(shown.problem)
            ? shown
            : { id, problem: found },
        );
      },
      () => undefined,
    );
    return () => {
      current = false;
    };
  }, [id, attempt, onLoggedOut]);

  const isKnown = useEffectEvent((one: number) => Boolean(answerFor(one)));
  useEffect(() => {
    for (const one of [next, previous]) {
      if (typeof one !== "number" || isKnown(one)) continue;
      getPhoto(one).then(
        (found) => {
          setAnswers((before) =>
            // Opening it asks again, and that answer is newer.
            before.some((answer) => answer.id === one)
              ? before
              : remember(before, { id: one, photo: found }),
          );
        },
        () => undefined, // opening it says why
      );
    }
  }, [previous, next]);

  const lookAgain = () => {
    setAttempt((before) => before + 1);
  };

  function toggleFull() {
    if (!photo || unavailable || isMovie) return;
    setFullId(full ? undefined : id);
    setLoadedId(undefined);
    setOriginal({ id, problem: null });
  }

  /** An image cannot say why it failed, so this asks. */
  async function fullFailed() {
    let reason: Problem = "cannotBeShown";
    try {
      reason = (await getOriginalProblem(id)) ?? reason;
    } catch (error) {
      if (isLoggedOut(error)) {
        onLoggedOut();
        return;
      }
    }
    setFullId((shown) => (shown === id ? undefined : shown));
    // Unless another photo is open by now.
    setOriginal((shown) =>
      shown && shown.id !== id ? shown : { id, problem: reason },
    );
  }

  /** Also tries again when something was wrong before. */
  function play(at: number) {
    starts.current += 1;
    setStoppedAt(undefined);
    setOriginal({ id, problem: null });
    setPlaying({ at });
    // On a phone, the list of moments is below the movie.
    area.current?.scrollIntoView({ block: "nearest" });
  }

  async function playerFailed(problem: PlayerProblem, at: number) {
    const start = starts.current;
    lostPlayer.current =
      document.activeElement instanceof HTMLVideoElement ||
      document.activeElement === document.body;
    setPlaying(undefined);
    setStoppedAt(problem === "stopped" ? at : undefined);
    // So that there is something to see.
    const first = people[0]?.moments[0];
    if (!chosen && first) moment?.onChoose(first);
    let reason: Problem = problem;
    try {
      reason = (await getOriginalProblem(id)) ?? problem;
    } catch (error) {
      if (isLoggedOut(error)) {
        onLoggedOut();
        return;
      }
      reason = "off";
    }
    // A slow disk can answer after someone has tried again.
    if (starts.current !== start) return;
    setOriginal((shown) =>
      shown && shown.id !== id ? shown : { id, problem: reason },
    );
  }

  useEffect(() => {
    if (playing || !lostPlayer.current) return;
    lostPlayer.current = false;
    playButton.current?.focus({ preventScroll: true });
  }, [playing]);

  function move(to: number | null | undefined, side: Side) {
    if (typeof to !== "number") return;
    setCameFrom({ id: to, before: id, side: side === 1 ? -1 : 1 });
    onMove(to);
  }

  useKeys(dialog, (event) => {
    const direction = DIRECTIONS[event.key];
    if (event.key === "Escape") {
      event.preventDefault(); // otherwise the browser closes the dialog, also from full size
      if (event.repeat) return;
      if (full) toggleFull();
      else onClose();
    } else if (full && direction) {
      event.preventDefault();
      const [right, down] = direction;
      if (!area.current) return;
      area.current.scrollLeft += right * STEP;
      area.current.scrollTop += down * STEP;
    } else if (event.key === "ArrowLeft") {
      move(previous, -1);
    } else if (event.key === "ArrowRight") {
      move(next, 1);
    } else {
      const letter = event.key.toUpperCase();
      const button = extra?.buttons.find((one) => one.letter === letter);
      // Holding a key must not go back and forth.
      if (button && !event.repeat) button.onPress();
    }
  });

  return (
    <dialog
      ref={dialog}
      className="viewer"
      aria-labelledby={title}
      onClose={() => {
        if (!dialog.current?.open) onClose();
      }}
    >
      <div className="tools">
        <button type="button" onClick={onClose}>
          {text.close}
        </button>
        {/* Never disabled for real, because that would take the keyboard away from them. */}
        <button
          type="button"
          aria-disabled={typeof previous !== "number"}
          onClick={() => {
            move(previous, -1);
          }}
        >
          {text.previousPhoto}
        </button>
        <button
          type="button"
          aria-disabled={typeof next !== "number"}
          onClick={() => {
            move(next, 1);
          }}
        >
          {text.nextPhoto}
        </button>
        <button
          type="button"
          aria-pressed={outlines}
          onClick={() => {
            setOutlines(!outlines);
          }}
        >
          {text.outlineFaces}
        </button>
        <button
          type="button"
          aria-pressed={full}
          aria-disabled={!photo || unavailable || isMovie}
          onClick={toggleFull}
        >
          {text.fullSize}
        </button>
        <a
          className="button"
          href={originalAddress(id)}
          download
          aria-disabled={!photo || unavailable}
          onClick={(event) => {
            if (!photo || unavailable) event.preventDefault();
          }}
        >
          {text.download}
        </a>
        {extra?.buttons.map(({ label, pressed, letter, onPress }) => (
          <ToggleButton
            key={label}
            label={label}
            pressed={pressed}
            busy={extra.busy}
            letter={letter}
            onPress={onPress}
          />
        ))}
        {extra?.problem && (
          <p className="problem" role="alert">
            {extra.problem}
          </p>
        )}
      </div>
      <PhotoPicture
        id={id}
        neighbours={{ previous, next }}
        detailsOf={(one) => answerFor(one)?.photo}
        outlines={outlines}
        asked={props.asked}
        full={full && photo !== undefined}
        area={area}
        canZoom={photo !== undefined && !unavailable && !isMovie}
        movie={
          playing ? (
            <MoviePlayer
              id={id}
              label={photo ? describePhoto(photo) : ""}
              start={playing}
              onFailed={(reason, at) => void playerFailed(reason, at)}
            />
          ) : (
            <MoviePicture
              {...(chosen &&
                whoIsChosen && {
                  still: {
                    movie: id,
                    face: chosen,
                    name: nameInMovie(whoIsChosen),
                    label: whoIsChosen.name ?? String(whoIsChosen.number),
                  },
                })}
              outlines={outlines}
              from={playFrom}
              button={playButton}
              onPlay={() => {
                play(playFrom);
              }}
            />
          )
        }
        onFull={(wanted) => {
          if (wanted !== full) toggleFull();
        }}
        onSwipe={move}
        onFullLoaded={() => {
          setLoadedId(id);
        }}
        onFullFailed={() => void fullFailed()}
      >
        {problem && (
          <div>
            <p role="alert">{problem}</p>
            <button
              type="button"
              onClick={() => {
                setAttempt(attempt + 1);
              }}
            >
              {text.tryAgain}
            </button>
          </div>
        )}
      </PhotoPicture>
      {/* Browsers need the tabIndex to scroll it with the keyboard. */}
      <section
        ref={side}
        className="side"
        aria-labelledby={title}
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
      >
        <h2 id={title}>{photo ? describePhoto(photo) : text.photos}</h2>
        {/* Read aloud after moving to another photo. */}
        <p role="status" className="only-read">
          {/* The key makes it news, also when the words are the same as for the photo before. */}
          {photo && <span key={id}>{describeWithFaces(photo)}</span>}
        </p>
        <p role="status">
          {full && loadedId !== id && text.loadingFullSize}
          {originalProblem && describeProblem(originalProblem, isMovie)}
        </p>
        <p className="hint for-keys">
          {full
            ? text.fullSizeKeys
            : isMovie
              ? text.movieKeys
              : text.viewerKeys}
        </p>
        {extra && (
          <p role="status" className="only-read">
            {extra.says}
          </p>
        )}
        {extra?.keysHint && <p className="hint for-keys">{extra.keysHint}</p>}
        <p className="hint for-fingers">
          {full
            ? text.fullSizeFingers
            : isMovie
              ? text.movieFingers
              : text.viewerFingers}
        </p>
        {isMovie && (
          <MovieMoments
            people={people}
            chosen={chosen}
            showsPicture={!playing}
            canPlay={originalProblem === null || originalProblem === "stopped"}
            onPlay={(face) => {
              moment?.onChoose(face);
              play(face.seen_from_ms ?? 0);
            }}
            onPicture={(face) => {
              setPlaying(undefined);
              setStoppedAt(undefined);
              moment?.onChoose(face);
              area.current?.scrollIntoView({ block: "nearest" });
            }}
            faceActions={(face) => props.faceActions?.(face, lookAgain)}
          />
        )}
        {photo && (
          <PhotoFacts
            key={id}
            photo={photo}
            faceActions={(face) => props.faceActions?.(face, lookAgain)}
            onOpen={(copy) => {
              side.current?.focus(); // the button is about to disappear
              onMove(copy);
            }}
            onChange={lookAgain}
          />
        )}
      </section>
    </dialog>
  );
}
