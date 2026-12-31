import type { Page } from "@playwright/test";

/** Narrow and wide phones, in CSS pixels. Turned, they are as high as this is wide. */
const PHONES = [
  { width: 320, height: 568 },
  { width: 360, height: 640 },
  { width: 375, height: 667 },
  { width: 390, height: 844 },
  { width: 430, height: 932 },
];

/**
 * What does not work well on a phone at the size the page has now. Only boxes and styles are
 * looked at, never the pictures. `largeTargets` asks for targets that fit a finger, which only the
 * pages for searching and viewing promise.
 */
function findProblems(page: Page, largeTargets: boolean) {
  return page.evaluate(async (largeTargets) => {
    // The browser may still be busy with the new size.
    for (let frame = 0; frame < 2; frame++)
      await new Promise((resolve) => requestAnimationFrame(resolve));
    const FINGER = 44;
    const READABLE = 14;
    const NO_ZOOM = 16; // Safari on iPhone zooms in on fields with smaller text
    const problems: string[] = [];
    const root = document.documentElement;
    // A dialog can be on top of another one, which is then out of reach.
    const top =
      [...document.querySelectorAll("dialog[open]")].at(-1) ?? document.body;
    const describe = (element: Element) => {
      const name = element.getAttribute("aria-label") ?? element.textContent;
      const kind = `${element.tagName.toLowerCase()}.${element.className}`;
      return `${kind} "${name.trim().slice(0, 30)}"`;
    };
    // Not those for screen readers alone.
    const isShown = (element: Element) =>
      element.checkVisibility({ visibilityProperty: true }) &&
      !element.closest(".only-read, .skip");

    for (const element of [root, document.body, top])
      if (element.scrollWidth > element.clientWidth)
        problems.push(
          `scrolls sideways: ${describe(element).slice(0, 20)} is ${String(element.scrollWidth)} wide`,
        );
    for (const element of top.querySelectorAll("*")) {
      // A photo in full size, the names on its outlines, and the map are cut off on purpose.
      if (!isShown(element) || element.closest(".stage, svg, .map > *"))
        continue;
      const { left, right } = element.getBoundingClientRect();
      if (left < -0.5 || right > root.clientWidth + 0.5)
        problems.push(`outside the screen: ${describe(element)}`);

      const size = parseFloat(getComputedStyle(element).fontSize);
      const hasText = [...element.childNodes].some(
        (node) => node.nodeType === Node.TEXT_NODE && node.nodeValue?.trim(),
      );
      if (hasText && size < READABLE)
        problems.push(`small text: ${describe(element)}, ${String(size)}`);
      if (element.matches("input, select, textarea") && size < NO_ZOOM)
        problems.push(`zooms in: ${describe(element)}, ${String(size)}`);
    }

    const scrolled = [root, top].map((element) => element.scrollTop);
    for (const control of top.querySelectorAll(
      "a[href], button, input, select, summary",
    )) {
      if (!isShown(control)) continue;
      // Touching its label does the same as touching a box to tick.
      const isTick = control.matches("[type=checkbox], [type=radio]");
      const target = (isTick && control.closest("label")) || control;
      const { width, height } = target.getBoundingClientRect();
      if (largeTargets && (width < FINGER - 0.1 || height < FINGER - 0.1))
        problems.push(
          `small target: ${describe(target)}, ${width.toFixed()} x ${height.toFixed()}`,
        );
      // Where the browser scrolls to when the keyboard gets here.
      target.scrollIntoView({ block: "start" });
      const box = target.getBoundingClientRect();
      const found = document.elementFromPoint(
        box.left + box.width / 2,
        box.top + Math.min(box.height, root.clientHeight) / 2,
      );
      if (!found || !(target.contains(found) || found.contains(target)))
        problems.push(
          `covered: ${describe(target)} by ${found ? describe(found) : "nothing"}`,
        );
    }
    [root, top].forEach((element, index) => {
      element.scrollTop = scrolled[index] ?? 0;
    });
    return [...new Set(problems)];
  }, largeTargets);
}

/** The problems on phones of every size, upright and sideways. Keeps the size of the page. */
export async function problemsOnPhones(
  page: Page,
  { largeTargets = true } = {},
): Promise<string[]> {
  const before = page.viewportSize();
  const all: string[] = [];
  for (const { width, height } of PHONES)
    for (const size of [
      { width, height },
      { width: height, height: width },
    ]) {
      await page.setViewportSize(size);
      const problems = await findProblems(page, largeTargets);
      const where = `${String(size.width)} x ${String(size.height)}`;
      all.push(...problems.map((problem) => `${where}: ${problem}`));
    }
  if (before) await page.setViewportSize(before);
  return all;
}
