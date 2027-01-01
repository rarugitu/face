import {
  type CSSProperties,
  type ReactNode,
  type RefObject,
  useEffect,
  useRef,
} from "react";
import { fullSizeAddress, type PhotoDetails, previewAddress } from "../api";
import { text } from "../text";
import { describeWithFaces } from "./describePhoto";
import {
  type Neighbours,
  type Side,
  startScale,
  type View,
  wholeScale,
} from "./gestures";
import { MoviePicture } from "./MoviePicture";
import { Outlines } from "./Outlines";
import { GAP } from "./strip";
import { showView, useTouch } from "./useTouch";

/** A face that stands out, and what its outline says. */
export interface AskedFace {
  id: number;
  label: string;
}

function scrollTo(area: HTMLElement, left: number, top: number) {
  area.scrollLeft = left;
  area.scrollTop = top;
}

/** The open photo, and those beside it. A neighbour whose number is not known yet is left out. */
function slidesOf(id: number, { previous, next }: Neighbours) {
  const slides: { id: number; side: 0 | Side }[] = [{ id, side: 0 }];
  if (typeof previous === "number" && previous !== id)
    slides.unshift({ id: previous, side: -1 });
  if (typeof next === "number" && next !== id && next !== previous)
    slides.push({ id: next, side: 1 });
  return slides;
}

/**
 * The photo, as large as fits or in full size. The box around it always has the proportions of the
 * upright photo, so the outlines fit at every size.
 *
 * The photos before and after it are beside it, out of sight until a finger pulls them in. Going on
 * to one of them keeps its element, so the browser has nothing to load or to draw again.
 */
export function PhotoPicture(props: {
  id: number;
  neighbours: Neighbours;
  /** What is known about a photo so far. */
  detailsOf: (id: number) => PhotoDetails | undefined;
  /** Shown while the open photo is not known. */
  children: ReactNode;
  /** What is on top of the preview of a movie: a picture of a moment, or the player. */
  movie: ReactNode;
  outlines: boolean;
  asked?: AskedFace | undefined;
  full: boolean;
  /** What scrolls in full size. */
  area: RefObject<HTMLDivElement | null>;
  /** False when there is no original to show in full size. */
  canZoom: boolean;
  onFull: (full: boolean) => void;
  onSwipe: (id: number, side: Side) => void;
  onFullLoaded: () => void;
  onFullFailed: () => void;
}) {
  const { id, neighbours, detailsOf, full, area } = props;
  const photo = detailsOf(id);
  const { width = 1, height = 1 } = photo ?? {};
  const strip = useRef<HTMLDivElement>(null);
  const zoomedTo = useRef<View>(undefined); // what two fingers chose for the full size

  useTouch({
    area,
    strip,
    id,
    neighbours,
    photo,
    full,
    canZoom: props.canZoom,
    onSwipe: props.onSwipe,
    onZoomIn: (view) => {
      zoomedTo.current = view;
      props.onFull(true);
    },
    onZoomOut: () => {
      props.onFull(false);
    },
  });

  useEffect(() => {
    const element = area.current;
    if (!full || !element) return;
    const size = { width, height };
    const inside = { width: element.clientWidth, height: element.clientHeight };
    const forFingers = window.matchMedia("(pointer: coarse)").matches;
    const inTheMiddle = {
      scale: forFingers
        ? startScale(wholeScale(size, inside), window.devicePixelRatio)
        : 1,
      onPhoto: { x: width / 2, y: height / 2 },
      inArea: { x: inside.width / 2, y: inside.height / 2 },
    };
    showView(element, zoomedTo.current ?? inTheMiddle, size);
    zoomedTo.current = undefined;

    // Dragging with a mouse. Trackpads scroll without help, and `useTouch` is for fingers.
    const stop = new AbortController();
    const listen = { signal: stop.signal };
    let from: { x: number; y: number } | undefined;
    element.addEventListener(
      "pointerdown",
      (event) => {
        const onScrollBar =
          event.target === element &&
          (event.offsetX > element.clientWidth ||
            event.offsetY > element.clientHeight);
        if (event.pointerType !== "mouse" || event.button !== 0 || onScrollBar)
          return;
        from = {
          x: element.scrollLeft + event.clientX,
          y: element.scrollTop + event.clientY,
        };
      },
      listen,
    );
    // On the whole window, so that dragging goes on outside the photo.
    window.addEventListener(
      "pointermove",
      (event) => {
        if (from && event.buttons === 1)
          scrollTo(element, from.x - event.clientX, from.y - event.clientY);
        else from = undefined;
      },
      listen,
    );
    return () => {
      stop.abort();
    };
  }, [full, area, width, height]);

  return (
    <div
      ref={area}
      className={full ? "stage full" : "stage"}
      {...(full && { role: "group", "aria-label": text.photoArea })}
      // Browsers need this to scroll it with the keyboard.
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={full ? 0 : undefined}
    >
      <div
        ref={strip}
        className="strip"
        style={{ "--gap": `${String(GAP)}px` } as CSSProperties}
      >
        {slidesOf(id, neighbours).map((slide) => (
          <div
            key={slide.id}
            className="slide"
            style={{ "--side": slide.side } as CSSProperties}
            aria-hidden={slide.side === 0 ? undefined : true}
          >
            <Slide
              id={slide.id}
              photo={detailsOf(slide.id)}
              isOpen={slide.side === 0}
              outlines={props.outlines}
              asked={props.asked}
              full={full && slide.side === 0}
              movie={slide.side === 0 ? props.movie : <MoviePicture />}
              onFullLoaded={props.onFullLoaded}
              onFullFailed={props.onFullFailed}
            />
            {slide.side === 0 && !photo && props.children}
          </div>
        ))}
      </div>
    </div>
  );
}

function Slide(props: {
  id: number;
  photo: PhotoDetails | undefined;
  isOpen: boolean;
  outlines: boolean;
  asked: AskedFace | undefined;
  full: boolean;
  movie: ReactNode;
  onFullLoaded: () => void;
  onFullFailed: () => void;
}) {
  const { id, photo, isOpen, asked } = props;
  if (!photo) return null;
  const isMovie = photo.kind === "movie";
  const size = { "--width": photo.width, "--height": photo.height };
  return (
    <div
      className={isMovie ? "picture movie" : "picture"}
      style={size as CSSProperties}
    >
      <img
        src={previewAddress(id)}
        alt={isOpen ? describeWithFaces(photo) : ""}
        draggable={false}
        fetchPriority={isOpen ? "auto" : "low"}
        onLoad={(event) => {
          // Ahead, so that a finger does not have to wait for it. A failure shows by itself.
          if (!isOpen) event.currentTarget.decode().catch(() => undefined);
        }}
      />
      {props.full && (
        <img
          src={fullSizeAddress(id)}
          alt=""
          draggable={false}
          onLoad={props.onFullLoaded}
          onError={props.onFullFailed}
        />
      )}
      {isMovie && props.movie}
      {props.outlines && !isMovie && (
        <Outlines
          faces={photo.faces}
          names={photo.faces.map((face) =>
            face.id === asked?.id ? asked.label : face.person?.name,
          )}
          asked={photo.faces.findIndex((face) => face.id === asked?.id)}
        />
      )}
    </div>
  );
}
