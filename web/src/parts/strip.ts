import {
  glideTime,
  type Neighbours,
  pulledTo,
  type Side,
  speedOf,
  swipeTo,
} from "./gestures";

/** Pixels between two photos. The styles of `.slide` use it too. */
export const GAP = 16;

const EASING = "cubic-bezier(0.25, 0.75, 0.5, 1)";

/**
 * Moves the open photo and the ones beside it, which lie next to each other on one strip. It writes
 * to the page by itself, because React would be too slow for every step of a finger.
 *
 * A glide starts when the finger lets go, and the page only hears then that another photo is open.
 * When that photo arrives, all photos change their places on the strip. `--at` makes up for that, so
 * the glide goes on as if nothing had happened.
 */
export function makeStrip(
  element: HTMLElement,
  page: {
    /** The photos beside the open one: null is nothing, and undefined is not known yet. */
    beside: () => Neighbours;
    onMove: (id: number, side: Side) => void;
  },
) {
  let offset = 0; // of the strip, in pixels
  let glide: Animation | undefined;
  let held: { from: number; points: { x: number; time: number }[] } | undefined;
  let leaving: { to: number; side: Side } | undefined; // until the page shows that photo
  let wishes = 0; // swipes that could not go on yet, and negative for photos before this one

  const width = () => element.getBoundingClientRect().width;
  const step = () => width() + GAP;

  function place(x: number) {
    offset = x;
    if (x === 0) element.style.removeProperty("transform");
    else element.style.transform = `translateX(${String(x)}px)`;
  }

  /** Stops where the strip is now, also halfway through a glide. */
  function stopGlide() {
    if (!glide) return;
    const { left } = element.getBoundingClientRect();
    const start = element.parentElement?.getBoundingClientRect().left ?? 0;
    glide.onfinish = null;
    glide.cancel();
    glide = undefined;
    const at = Number(element.style.getPropertyValue("--at"));
    element.style.removeProperty("--at");
    place(left - start + at * step());
  }

  function glideTo(x: number, speed: number) {
    stopGlide();
    const from = offset;
    place(x);
    const isCalm = window.matchMedia(
      "(prefers-reduced-motion: reduce)",
    ).matches;
    if (from === x || isCalm) return;
    glide = element.animate(
      [
        { transform: `translateX(${String(from)}px)` },
        { transform: `translateX(${String(x)}px)` },
      ],
      { duration: glideTime(x - from, speed), easing: EASING },
    );
    glide.onfinish = () => {
      glide = undefined;
      if (leaving) return; // the page is slower than the glide
      element.style.removeProperty("--at");
      place(0);
    };
  }

  const wanted = () => {
    const { previous, next } = page.beside();
    return wishes > 0 ? next : previous;
  };

  /** One photo farther, if there is one. */
  function go(speed: number) {
    const to = wanted();
    if (typeof to !== "number") {
      if (to === null) wishes = 0;
      glideTo(0, speed);
      return;
    }
    const side = wishes > 0 ? 1 : -1;
    wishes -= side;
    const mine = { to, side } as const;
    leaving = mine;
    glideTo(-side * step(), speed);
    const tell = () => {
      if (leaving === mine) page.onMove(to, side);
    };
    // Once the browser glides by itself, it does not have to wait for the page. A finger that
    // stops the glide does not change where it leads.
    if (glide) glide.ready.then(tell, tell);
    else tell();
  }

  function reset() {
    held = leaving = undefined;
    wishes = 0;
    stopGlide();
    place(0);
  }

  return {
    reset,

    /** A finger is on the photo. */
    hold() {
      stopGlide();
      held = { from: offset, points: [] };
    },

    /** The finger is this far from where it started to pull. */
    pull(moved: number, time: number) {
      if (!held) return;
      held.points.push({ x: moved, time });
      place(pulledTo(held.from, moved, page.beside(), step()));
    },

    /** Goes on to another photo, or back. Without a last place, the finger only touched it. */
    letGo(moved?: number, time = 0) {
      if (!held) return;
      const { points } = held;
      held = undefined;
      let side: Side | null = null;
      let speed = 0;
      if (moved !== undefined) {
        points.push({ x: moved, time });
        speed = speedOf(points);
        side = swipeTo({ moved, speed, offset, width: width() });
      }
      if (side) wishes = wishes * side < 0 ? side : wishes + side;
      // The page still shows the photo before, so it does not know yet what comes after this one.
      if (leaving) return;
      if (wishes) go(speed);
      else glideTo(0, speed);
    },

    /** The page now shows this photo. */
    arrive(id: number) {
      if (leaving?.to !== id) {
        reset(); // with a button or a key
        return;
      }
      const { side } = leaving;
      leaving = undefined;
      if (glide) {
        element.style.setProperty("--at", String(side));
        return;
      }
      place(offset + side * step());
      if (held) held.from += side * step();
      else glideTo(0, 0);
    },

    /** Something new is known about the photos beside this one. */
    goOn() {
      if (wishes && !held && !leaving && wanted() !== undefined) go(0);
    },
  };
}

export type Strip = ReturnType<typeof makeStrip>;
