import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";

// The tests look for the English texts, whatever language this computer has.
if ("window" in globalThis) {
  const { showIn } = await import("./text");
  beforeEach(() => {
    showIn("en");
  });
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

// The test environment draws nothing, so there is nowhere to scroll to.
if ("Element" in globalThis) Element.prototype.scrollIntoView = () => undefined;

// The test environment has no dialogs. The journeys test them in real browsers.
if ("HTMLDialogElement" in globalThis) {
  Object.assign(HTMLDialogElement.prototype, {
    showModal(this: HTMLDialogElement) {
      this.open = true;
    },
    close(this: HTMLDialogElement) {
      this.open = false;
    },
  });
}

// It plays nothing either.
if ("HTMLMediaElement" in globalThis)
  Object.assign(HTMLMediaElement.prototype, {
    play: () => Promise.resolve(),
    pause: () => undefined,
    load: () => undefined,
  });

// The test environment has no screen. This is a computer with a mouse.
if ("window" in globalThis)
  Object.assign(window, {
    matchMedia: () => ({
      ...{ matches: false },
      ...{ addEventListener: () => undefined },
      ...{ removeEventListener: () => undefined },
    }),
    ResizeObserver: class {
      observe() {}
      disconnect() {}
    },
  });

// It draws nothing either.
if ("HTMLCanvasElement" in globalThis)
  HTMLCanvasElement.prototype.getContext = () => null;
