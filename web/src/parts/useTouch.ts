import { type RefObject, useEffect, useEffectEvent } from "react";
import {
  distance,
  isAtEdge,
  isClearlyLarger,
  limitScale,
  middle,
  placeOnPhoto,
  type Point,
  scrollFor,
  type Size,
  swipeOf,
  type View,
  wholeScale,
} from "./gestures";

const sizeOf = (area: HTMLElement): Size => ({
  width: area.clientWidth,
  height: area.clientHeight,
});

/** The photo inside the area, which is also the only thing in it. */
const pictureIn = (area: HTMLElement) => area.firstElementChild as HTMLElement;

const scaleOf = (area: HTMLElement) =>
  Number(pictureIn(area).style.getPropertyValue("--scale")) || 1;

/** Shows this part of a photo in full size. */
export function showView(area: HTMLElement, view: View, photo: Size) {
  pictureIn(area).style.setProperty("--scale", String(view.scale));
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
  photo: Size;
  full: boolean;
  /** False when there is no original to show in full size. */
  canZoom: boolean;
  onSwipe: (to: "previous" | "next") => void;
  /** Starts the full size with this view. */
  onZoomIn: (view: View) => void;
  /** Someone made the full size as small as the whole photo. */
  onZoomOut: () => void;
}) {
  const { area, photo, full } = props;
  const { width, height } = photo;
  const swiped = useEffectEvent(props.onSwipe);
  const zoomedIn = useEffectEvent(props.onZoomIn);
  const zoomedOut = useEffectEvent(props.onZoomOut);
  const mayZoom = useEffectEvent(() => props.canZoom);

  useEffect(() => {
    const element = area.current;
    if (!element) return;
    const size = { width, height };
    const picture = pictureIn(element);
    const fingers = new Map<number, Point>();
    let swipe: Point | undefined; // where it started
    let pan: Point | undefined; // where the finger holds the photo in full size
    let pinch: { start: View; apart: number; now: View } | undefined;

    const inArea = ({ x, y }: Point): Point => {
      const { left, top } = element.getBoundingClientRect();
      return { x: x - left, y: y - top };
    };
    const whole = () => wholeScale(size, sizeOf(element));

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
      const onPhoto = placeOnPhoto(at, scroll, scale, size, sizeOf(element));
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
        showView(element, pinch.now, size);
        return;
      }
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
    function letGo() {
      for (const name of ["transform-origin", "scale", "translate"])
        picture.style.removeProperty(name);
    }

    function down(event: PointerEvent) {
      if (event.pointerType !== "touch") return;
      const finger = { x: event.clientX, y: event.clientY };
      fingers.set(event.pointerId, finger);
      const [one, other] = fingers.values();
      swipe = undefined;
      if (one && other) {
        if (fingers.size > 2) return;
        letGo();
        startPinch(one, other);
      } else if (full) startPan(finger);
      else {
        // On a page that is zoomed in, people move around in it.
        const isZoomed = (window.visualViewport?.scale ?? 1) > 1.01;
        if (!isZoomed && !isAtEdge(finger.x, window.innerWidth)) swipe = finger;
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
      } else if (swipe)
        picture.style.translate = `${String(finger.x - swipe.x)}px`;
    }

    function up(event: PointerEvent) {
      if (!fingers.delete(event.pointerId)) return;
      const from = swipe;
      swipe = undefined;
      if (!full) letGo();
      // The browser cancels a touch when it does something with it by itself.
      const isCancelled = event.type === "pointercancel";
      if (isCancelled) pinch = undefined;
      else endPinch();
      // The other finger goes on alone.
      const [rest] = fingers.values();
      if (full && rest) startPan(rest);
      if (!from || isCancelled) return;
      const to = swipeOf(from, { x: event.clientX, y: event.clientY });
      if (to) swiped(to);
    }

    /** Otherwise the browser can take two fingers for scrolling. */
    function keepBrowserAway(event: TouchEvent) {
      if (event.touches.length > 1 && event.cancelable) event.preventDefault();
    }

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
      letGo();
    };
  }, [area, width, height, full]);
}
