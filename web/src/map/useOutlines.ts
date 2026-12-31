import { useEffect, useState } from "react";
import { loadFar, loadNear, type Outlines } from "./outlines";

const NEAR = 5; // from this zoom on, the rough outlines look rough

/** The outlines for this zoom. The exact ones are only loaded when someone looks closer. */
export function useOutlines(zoom: number | undefined) {
  const [far, setFar] = useState<Outlines>();
  const [near, setNear] = useState<Outlines>();
  const wantsNear = zoom !== undefined && zoom >= NEAR;

  // Without outlines, the photos are still in their places. So a failure is not worth a message.
  useEffect(() => {
    loadFar().then(setFar, () => undefined);
  }, []);
  useEffect(() => {
    if (wantsNear && !near) loadNear().then(setNear, () => undefined);
  }, [wantsNear, near]);

  return { outlines: (wantsNear && near) || far, names: far?.names ?? [] };
}
