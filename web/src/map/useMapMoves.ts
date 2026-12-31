import { type RefObject, useEffect, useEffectEvent } from "react";
import { distance, middle, type Point } from "../parts/gestures";

const SLIP = 6; // pixels that a click or a tap may move
/** Zooms for each pixel that a wheel turns. One notch is about 100. */
const WHEEL = 1 / 250;
const LINE = 16; // some wheels count lines
const PINCH = 4; // browsers report two fingers on a trackpad as a slow wheel with Ctrl
const MOST = 1; // zooms at once

/** Safari on a Mac reports two fingers on a trackpad like this, and has no type for it. */
interface GestureEvent extends UIEvent {
  scale: number;
  clientX: number;
  clientY: number;
}

/**
 * Moves the map with a mouse, a trackpad or fingers. The styles of `.map` keep the browser from
 * scrolling the page with a finger on the map.
 */
export function useMapMoves(props: {
  area: RefObject<HTMLElement | null>;
  /** The map follows the finger by this many pixels. */
  onMove: (right: number, down: number) => void;
  onZoom: (by: number, at: Point) => void;
}) {
  const { area } = props;
  const moved = useEffectEvent(props.onMove);
  const zoomed = useEffectEvent(props.onZoom);

  useEffect(() => {
    const element = area.current;
    if (!element) return;
    const pointers = new Map<number, Point>();
    let start: Point | undefined; // of a click that may still become a movement
    let hasMoved = false;
    let gestureScale = 1;

    const inArea = (event: { clientX: number; clientY: number }): Point => {
      const { left, top } = element.getBoundingClientRect();
      return { x: event.clientX - left, y: event.clientY - top };
    };

    function down(event: PointerEvent) {
      if (event.pointerType === "mouse" && event.button !== 0) return;
      if (pointers.size === 0) {
        hasMoved = false;
        start = inArea(event);
      }
      pointers.set(event.pointerId, inArea(event));
    }

    function move(event: PointerEvent) {
      const before = pointers.get(event.pointerId);
      if (!before) return;
      // The button was released outside the window.
      if (event.pointerType === "mouse" && event.buttons === 0) {
        pointers.delete(event.pointerId);
        return;
      }
      const now = inArea(event);
      const other = [...pointers].find(([id]) => id !== event.pointerId)?.[1];
      if (!hasMoved && !other && start && distance(start, now) < SLIP) return;
      hasMoved = true;
      pointers.set(event.pointerId, now);
      if (!other) {
        moved(now.x - before.x, now.y - before.y);
        return;
      }
      const [from, to] = [middle(before, other), middle(now, other)];
      moved(to.x - from.x, to.y - from.y);
      const apart = Math.max(distance(before, other), 1);
      zoomed(Math.log2(Math.max(distance(now, other), 1) / apart), to);
    }

    function up(event: PointerEvent) {
      pointers.delete(event.pointerId);
    }

    /** Letting go of the map on a circle must not open it. */
    function click(event: MouseEvent) {
      // A key that presses a button makes a click too, with a detail of 0.
      if (!hasMoved || event.detail === 0) return;
      hasMoved = false;
      event.preventDefault();
      event.stopPropagation();
    }

    function doubleClick(event: MouseEvent) {
      if (event.target instanceof Element && event.target.closest("button"))
        return;
      zoomed(1, inArea(event));
    }

    function wheel(event: WheelEvent) {
      event.preventDefault();
      const pixels =
        event.deltaY *
        (event.deltaMode === WheelEvent.DOM_DELTA_PIXEL ? 1 : LINE);
      const by = -pixels * WHEEL * (event.ctrlKey ? PINCH : 1);
      if (by) zoomed(Math.min(Math.max(by, -MOST), MOST), inArea(event));
    }

    function gestureStart(event: Event) {
      event.preventDefault();
      gestureScale = 1;
    }

    function gestureChange(event: Event) {
      event.preventDefault();
      if (pointers.size > 0) return; // fingers on a screen, which are followed already
      const { scale } = event as GestureEvent;
      zoomed(Math.log2(scale / gestureScale), inArea(event as GestureEvent));
      gestureScale = scale;
    }

    const stop = new AbortController();
    const listen = { signal: stop.signal };
    element.addEventListener("pointerdown", down, listen);
    // On the whole window, so that dragging goes on outside the map.
    window.addEventListener("pointermove", move, listen);
    window.addEventListener("pointerup", up, listen);
    window.addEventListener("pointercancel", up, listen);
    element.addEventListener("click", click, { ...listen, capture: true });
    element.addEventListener("dblclick", doubleClick, listen);
    const active = { ...listen, passive: false };
    element.addEventListener("wheel", wheel, active);
    element.addEventListener("gesturestart", gestureStart, active);
    element.addEventListener("gesturechange", gestureChange, active);
    return () => {
      stop.abort();
    };
  }, [area]);
}
