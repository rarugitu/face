import { type CSSProperties, type RefObject, useEffect, useRef } from "react";
import { fullSizeAddress, type PhotoDetails, previewAddress } from "../api";
import { text } from "../text/en";
import { describeWithFaces } from "./describePhoto";
import { startScale, type View, wholeScale } from "./gestures";
import { Outlines } from "./Outlines";
import { showView, useTouch } from "./useTouch";

function scrollTo(area: HTMLElement, left: number, top: number) {
  area.scrollLeft = left;
  area.scrollTop = top;
}

/**
 * The photo, as large as fits or in full size. The box around it always has the proportions of the
 * upright photo, so the outlines fit at every size.
 */
export function PhotoPicture(props: {
  photo: PhotoDetails;
  outlines: boolean;
  full: boolean;
  /** What scrolls in full size. */
  area: RefObject<HTMLDivElement | null>;
  /** False when there is no original to show in full size. */
  canZoom: boolean;
  onFull: (full: boolean) => void;
  onSwipe: (to: "previous" | "next") => void;
  onFullLoaded: () => void;
  onFullFailed: () => void;
}) {
  const { photo, full, area } = props;
  const { width, height } = photo;
  const zoomedTo = useRef<View>(undefined); // what two fingers chose for the full size

  useTouch({
    area,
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

  const size = { "--width": width, "--height": height };
  return (
    <div
      ref={area}
      className={full ? "stage full" : "stage"}
      {...(full && { role: "group", "aria-label": text.photoArea })}
      // Browsers need this to scroll it with the keyboard.
      // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
      tabIndex={full ? 0 : undefined}
    >
      <div className="picture" style={size as CSSProperties}>
        <img
          src={previewAddress(photo.id)}
          alt={describeWithFaces(photo)}
          draggable={false}
        />
        {full && (
          <img
            src={fullSizeAddress(photo.id)}
            alt=""
            draggable={false}
            onLoad={props.onFullLoaded}
            onError={props.onFullFailed}
          />
        )}
        {props.outlines && (
          <Outlines
            faces={photo.faces}
            names={photo.faces.map((face) => face.person?.name)}
          />
        )}
      </div>
    </div>
  );
}
