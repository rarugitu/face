import {
  type RefObject,
  useEffect,
  useEffectEvent,
  useLayoutEffect,
  useRef,
} from "react";
import {
  distance,
  goesSideways,
  isAtEdge,
  isClearlyLarger,
  limitScale,
  middle,
  type Neighbours,
  placeOnPhoto,
  type Point,
  scrollFor,
  type Side,
  type Size,
  type View,
  wholeScale,
} from "./gestures";
import { makeStrip, type Strip } from "./strip";

const sizeOf = (area: HTMLElement): Size => ({
  width: area.clientWidth,
  height: area.clientHeight,
});

/** The open photo inside the area, and not the ones beside it. */
const pictureIn = (area: HTMLElement) =>
  area.querySelector<HTMLElement>(".slide:not([aria-hidden]) > .picture");

const scaleOf = (area: HTMLElement) =>
  Number(pictureIn(area)?.style.getPropertyValue("--scale")) || 1;

const PLAYER_BUTTONS = 96; // pixels at the bottom of a movie, where the browser has its controls

/** Whether a finger is on the controls of a movie. Nothing says so, but they are at its bottom. */
function isOnPlayer({ target, clientY }: PointerEvent): boolean {
  return (
    target instanceof HTMLVideoElement &&
    clientY > target.getBoundingClientRect().bottom - PLAYER_BUTTONS
  );
}

/** Shows this part of a photo in full size. */
export function showView(area: HTMLElement, view: View, photo: Size) {
  pictureIn(area)?.style.setProperty("--scale", String(view.scale));
  const { x, y } = scrollFor(view, photo, sizeOf(area));
  area.scrollLeft = x;
  area.scrollTop = y;
}

/**
 * Fingers on a photo. They swipe to other photos, and zoom in to the full size. There, they move the
 * photo and zoom. The styles of `.stage` tell the browser what it still does by itself: scrolling up
 * and down next to the full size, and going back with a swipe from the edge of the screen.
 */
export function useTouch(props: {
  area: RefObject<HTMLElement | null>;
  /** What holds the open photo and the ones beside it. */
  strip: RefObject<HTMLElement | null>;
  id: number;
  neighbours: Neighbours;
  /** Undefined until it is known. */
  photo: Size | undefined;
  full: boolean;
  /** False when there is no original to show in full size. */
  canZoom: boolean;
  onSwipe: (id: number, side: Side) => void;
  /** Starts the full size with this view. */
  onZoomIn: (view: View) => void;
  /** Someone made the full size as small as the whole photo. */
  onZoomOut: () => void;
}) {
  const { area, strip, id, full } = props;
  const { previous, next } = props.neighbours;
  const moving = useRef<Strip>(undefined);
  const swiped = useEffectEvent(props.onSwipe);
  const zoomedIn = useEffectEvent(props.onZoomIn);
  const zoomedOut = useEffectEvent(props.onZoomOut);
  const mayZoom = useEffectEvent(() => props.canZoom);
  const getSize = useEffectEvent(
    () => props.photo ?? { width: 1, height: 1 }, // nobody can zoom in on it yet
  );
  const getNeighbours = useEffectEvent(() => props.neighbours);

  useLayoutEffect(() => {
    if (!strip.current) return;
    const made = makeStrip(strip.current, {
      beside: () => getNeighbours(),
      onMove: (to, side) => {
        swiped(to, side);
      },
    });
    moving.current = made;
    return made.reset;
  }, [strip]);

  // Before the browser draws, because all photos have just changed their places.
  useLayoutEffect(() => {
    moving.current?.arrive(id);
  }, [id]);

  useEffect(() => {
    moving.current?.goOn();
  }, [id, previous, next]);

  useEffect(() => {
    const element = area.current;
    if (!element) return;
    const fingers = new Map<number, Point>();
    let swipe: { from: Point; isClear: boolean } | undefined;
    let pan: Point | undefined; // where the finger holds the photo in full size
    let zoomed: HTMLElement | undefined; // the photo that two fingers make larger
    let pinch: { start: View; apart: number; now: View } | undefined;

    const inArea = ({ x, y }: Point): Point => {
      const { left, top } = element.getBoundingClientRect();
      return { x: x - left, y: y - top };
    };
    const whole = () => wholeScale(getSize(), sizeOf(element));

    /** From here on, not step by step, because browsers round how far they scroll. */
    function startPan(finger: Point) {
      if (!element) return;
      pan = {
        x: element.scrollLeft + finger.x,
        y: element.scrollTop + finger.y,
      };
    }

    function startPinch(one: Point, other: Point) {
      if (!element || !(full || mayZoom())) return;
      const scale = full ? scaleOf(element) : whole();
      const at = inArea(middle(one, other));
      // Outside the full size, nothing in the area scrolls.
      const scroll = { x: element.scrollLeft, y: element.scrollTop };
      const onPhoto = placeOnPhoto(
        at,
        scroll,
        scale,
        getSize(),
        sizeOf(element),
      );
      const start = { scale, onPhoto, inArea: at };
      pinch = { start, now: start, apart: Math.max(distance(one, other), 1) };
    }

    function movePinch(one: Point, other: Point) {
      if (!element || !pinch) return;
      const { start, apart } = pinch;
      const scale = limitScale(
        (start.scale * distance(one, other)) / apart,
        whole(),
      );
      const at = inArea(middle(one, other));
      pinch.now = { scale, onPhoto: start.onPhoto, inArea: at };
      if (full) {
        showView(element, pinch.now, getSize());
        return;
      }
      const picture = pictureIn(element);
      if (!picture) return;
      zoomed = picture;
      const { x, y } = start.onPhoto;
      picture.style.transformOrigin = `${String(x * start.scale)}px ${String(y * start.scale)}px`;
      picture.style.scale = String(scale / start.scale);
      picture.style.translate = `${String(at.x - start.inArea.x)}px ${String(at.y - start.inArea.y)}px`;
    }

    function endPinch() {
      if (!pinch) return;
      const { start, now } = pinch;
      pinch = undefined;
      const isLarger = isClearlyLarger(now.scale, whole());
      if (!full && isLarger) zoomedIn(now);
      if (full && !isLarger && now.scale < start.scale) zoomedOut();
    }

    /** Puts the photo back to where its styles want it. */
    function endZoom() {
      for (const name of ["transform-origin", "scale", "translate"])
        zoomed?.style.removeProperty(name);
      zoomed = undefined;
    }

    function down(event: PointerEvent) {
      if (event.pointerType !== "touch") return;
      const finger = { x: event.clientX, y: event.clientY };
      fingers.set(event.pointerId, finger);
      const [one, other] = fingers.values();
      swipe = undefined;
      if (one && other) {
        if (fingers.size > 2) return;
        endZoom();
        moving.current?.reset();
        startPinch(one, other);
      } else if (full) startPan(finger);
      else {
        // On a page that is zoomed in, people move around in it.
        const isZoomed = (window.visualViewport?.scale ?? 1) > 1.01;
        if (isZoomed || isAtEdge(finger.x, window.innerWidth)) return;
        if (isOnPlayer(event) || document.fullscreenElement) return;
        swipe = { from: finger, isClear: false };
        moving.current?.hold();
      }
    }

    function move(event: PointerEvent) {
      if (!element || !fingers.has(event.pointerId)) return;
      const finger = { x: event.clientX, y: event.clientY };
      fingers.set(event.pointerId, finger);
      const [one, other] = fingers.values();
      if (one && other) movePinch(one, other);
      else if (full && pan) {
        element.scrollLeft = pan.x - finger.x;
        element.scrollTop = pan.y - finger.y;
      } else if (swipe) moveSwipe(finger, event.timeStamp);
    }

    function moveSwipe(finger: Point, time: number) {
      if (!swipe) return;
      if (!swipe.isClear) {
        const isSideways = goesSideways(swipe.from, finger);
        if (isSideways === null) return;
        if (!isSideways) {
          swipe = undefined;
          moving.current?.letGo();
          return;
        }
        // From here on, so that the photo does not jump to the finger.
        swipe = { from: finger, isClear: true };
      }
      moving.current?.pull(finger.x - swipe.from.x, time);
    }

    function up(event: PointerEvent) {
      if (!fingers.delete(event.pointerId)) return;
      const last = swipe;
      swipe = undefined;
      if (!full) endZoom();
      // The browser cancels a touch when it does something with it by itself.
      const isCancelled = event.type === "pointercancel";
      if (isCancelled) pinch = undefined;
      else endPinch();
      // The other finger goes on alone.
      const [rest] = fingers.values();
      if (full && rest) startPan(rest);
      if (last?.isClear && !isCancelled)
        moving.current?.letGo(event.clientX - last.from.x, event.timeStamp);
      else if (last) moving.current?.letGo();
    }

    /** Otherwise the browser can take two fingers for scrolling. */
    function keepBrowserAway(event: TouchEvent) {
      if (event.touches.length > 1 && event.cancelable) event.preventDefault();
    }

    // No finger from before counts here.
    moving.current?.reset();
    const stop = new AbortController();
    const listen = { signal: stop.signal };
    element.addEventListener("pointerdown", down, listen);
    element.addEventListener("pointermove", move, listen);
    element.addEventListener("pointerup", up, listen);
    element.addEventListener("pointercancel", up, listen);
    element.addEventListener("touchstart", keepBrowserAway, {
      ...listen,
      passive: false,
    });
    return () => {
      stop.abort();
      endZoom();
    };
  }, [area, full]);
}
