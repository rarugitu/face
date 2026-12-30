import { useEffect, useState } from "react";

/** Accepts files dropped anywhere on the page. Without this, the browser would open them. */
export function useDroppedFiles(onFiles: (files: File[]) => void) {
  const [hovering, setHovering] = useState(false);
  useEffect(() => {
    const stop = new AbortController();
    const listen = { signal: stop.signal };
    const holdsFiles = (event: DragEvent) =>
      event.dataTransfer?.types.includes("Files") ?? false;

    function over(event: DragEvent) {
      if (!holdsFiles(event)) return;
      event.preventDefault();
      setHovering(true);
    }
    function leave(event: DragEvent) {
      if (!event.relatedTarget) setHovering(false);
    }
    function drop(event: DragEvent) {
      if (!holdsFiles(event)) return;
      event.preventDefault();
      setHovering(false);
      onFiles([...(event.dataTransfer?.files ?? [])]);
    }
    document.addEventListener("dragover", over, listen);
    document.addEventListener("dragleave", leave, listen);
    document.addEventListener("drop", drop, listen);
    return () => {
      stop.abort();
    };
  }, [onFiles]);
  return hovering;
}
