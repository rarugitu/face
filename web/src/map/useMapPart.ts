import { useEffect, useState } from "react";
import { type Area, getMapPart, type MapPart, RequestFailed } from "../api";
import type { Size } from "../parts/gestures";
import { areaOf, holds, type View } from "./view";

const WAIT = 120; // milliseconds without a movement
const AROUND = 0.5; // of the box, on each side, so that moving a little asks for nothing

/**
 * The photos and names for this view. They stay until the next ones arrive. The server gathers the
 * photos for whole zooms, and between two of them the circles only move apart.
 */
export function useMapPart(
  view: View | undefined,
  size: Size,
  onLoggedOut: () => void,
) {
  const [known, setKnown] = useState<{
    zoom: number;
    area: Area;
    part: MapPart;
  }>();
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  const zoom = view && Math.floor(view.zoom + 1e-6);
  const isKnown =
    view &&
    known &&
    known.zoom === zoom &&
    holds(known.area, areaOf(view, size));
  // The same text for the same part, so that nothing is asked twice.
  const wanted =
    view && !isKnown ? JSON.stringify(areaOf(view, size, AROUND)) : "";

  useEffect(() => {
    if (!wanted || zoom === undefined) return;
    let isOld = false;
    const area = JSON.parse(wanted) as Area;
    const timer = setTimeout(() => {
      getMapPart(zoom, area).then(
        (part) => {
          if (isOld) return;
          setKnown({ zoom, area, part });
          setFailed(false);
        },
        (error: unknown) => {
          if (isOld) return;
          if (error instanceof RequestFailed && error.status === 401)
            onLoggedOut();
          else setFailed(true);
        },
      );
    }, WAIT);
    return () => {
      isOld = true;
      clearTimeout(timer);
    };
  }, [wanted, zoom, attempt, onLoggedOut]);

  return {
    /** The zoom of the circles, which can be a moment behind. */
    zoom: known?.zoom ?? 0,
    part: known?.part,
    failed,
    again: () => {
      setAttempt((last) => last + 1);
    },
  };
}
