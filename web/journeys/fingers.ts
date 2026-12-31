import type { Page } from "@playwright/test";

interface Point {
  x: number;
  y: number;
}

const STEPS = 8;

/**
 * Puts one or more fingers on the page and moves each of them. What it returns lifts them. In
 * Chromium these are real touches, so the browser may also scroll or zoom as on a phone. Playwright
 * cannot do that in WebKit, so there the page gets the events that such touches cause.
 */
export async function pull(
  page: Page,
  ...fingers: [from: Point, to: Point][]
): Promise<() => Promise<void>> {
  const at = (step: number) =>
    fingers.map(([from, to], id) => ({
      id,
      x: from.x + ((to.x - from.x) * step) / STEPS,
      y: from.y + ((to.y - from.y) * step) / STEPS,
    }));
  const moves = Array.from({ length: STEPS + 1 }, (_, step) => at(step));

  if (page.context().browser()?.browserType().name() === "chromium") {
    const session = await page.context().newCDPSession(page);
    for (const [step, touchPoints] of moves.entries())
      await session.send("Input.dispatchTouchEvent", {
        type: step === 0 ? "touchStart" : "touchMove",
        touchPoints,
      });
    return async () => {
      await session.send("Input.dispatchTouchEvent", {
        type: "touchEnd",
        touchPoints: [],
      });
      await session.detach();
    };
  }

  const lift = await page.evaluateHandle((moves) => {
    // Phones send all events of a finger to where it came down.
    const targets = (moves[0] ?? []).map(({ x, y }) =>
      document.elementFromPoint(x, y),
    );
    const send = (type: string, step: number) => {
      for (const { id, x, y } of moves.at(step) ?? [])
        targets[id]?.dispatchEvent(
          new PointerEvent(type, {
            ...{ pointerType: "touch", pointerId: id + 10, bubbles: true },
            ...{ clientX: x, clientY: y, isPrimary: id === 0 },
          }),
        );
    };
    send("pointerdown", 0);
    for (let step = 1; step < moves.length; step++) send("pointermove", step);
    return () => {
      send("pointerup", -1);
    };
  }, moves);
  return async () => {
    await lift.evaluate((up) => {
      up();
    });
  };
}

/** Like `pull`, and lifts the fingers at once. */
export async function drag(page: Page, ...fingers: [from: Point, to: Point][]) {
  const lift = await pull(page, ...fingers);
  await lift();
  // Right after a swipe, Chromium takes a touch for stopping it and not for a button.
  if (page.context().browser()?.browserType().name() === "chromium")
    await page.waitForTimeout(500);
}
