import { useEffectEvent, useLayoutEffect, useRef } from "react";
import { movieAddress } from "../api";

const NETWORK_ERROR = 2; // `MediaError.MEDIA_ERR_NETWORK`

/** Where to play from, in thousandths of a second. Each jump is a new one, also to the same time. */
export interface Start {
  at: number;
}

/** What went wrong: the browser cannot show it, or nothing more arrived. */
export type PlayerProblem = "cannotBePlayed" | "stopped";

/**
 * The movie itself, with the controls of the browser. It is only there while someone watches, so
 * nothing of a movie is loaded before that, and it stops when it goes.
 */
export function MoviePlayer(props: {
  id: number;
  label: string;
  start: Start;
  /** `at` is where it stopped. */
  onFailed: (problem: PlayerProblem, at: number) => void;
}) {
  const { id, start } = props;
  const video = useRef<HTMLVideoElement>(null);
  const failed = useEffectEvent(props.onFailed);

  useLayoutEffect(() => {
    const element = video.current;
    if (!element) return;
    const stop = new AbortController();
    const listen = { signal: stop.signal };
    element.addEventListener(
      "error",
      () => {
        const isLost = element.error?.code === NETWORK_ERROR;
        failed(
          isLost ? "stopped" : "cannotBePlayed",
          Math.floor(element.currentTime * 1000),
        );
      },
      listen,
    );
    // Some browsers play only the sound when they do not know the kind of picture.
    element.addEventListener(
      "loadeddata",
      () => {
        if (element.videoWidth === 0) failed("cannotBePlayed", 0);
      },
      listen,
    );
    element.src = movieAddress(id);
    // The button that started it has just gone.
    if (document.activeElement === document.body)
      element.focus({ preventScroll: true });
    return () => {
      stop.abort();
      // Otherwise the browser may go on loading.
      element.pause();
      element.removeAttribute("src");
      element.load();
    };
  }, [id]);

  // Before the browser does anything else, because Safari only plays sound right after a click.
  useLayoutEffect(() => {
    const element = video.current;
    if (!element) return;
    const stop = new AbortController();
    const jump = () => {
      element.currentTime = start.at / 1000;
    };
    if (element.readyState >= HTMLMediaElement.HAVE_METADATA) jump();
    else
      element.addEventListener("loadedmetadata", jump, {
        once: true,
        signal: stop.signal,
      });
    // Where the browser refuses, its own button is there. What is wrong comes as an "error".
    element.play().catch(() => undefined);
    return () => {
      stop.abort();
    };
  }, [start]);

  return (
    // Nobody writes captions for family movies.
    // eslint-disable-next-line jsx-a11y/media-has-caption
    <video
      ref={video}
      aria-label={props.label}
      tabIndex={0}
      controls
      playsInline
    />
  );
}
