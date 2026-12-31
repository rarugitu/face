import { useEffect, useRef, useState } from "react";
import type { MapPart } from "../api";
import type { Size } from "../parts/gestures";
import { countryName } from "../parts/searchAddress";
import { useLanguage } from "../parts/useLanguage";
import { drawMap } from "./draw";
import { useOutlines } from "./useOutlines";
import type { View } from "./view";

/** Land, borders and names. Only a picture: everything in it is also in the list of places. */
export function MapCanvas(props: {
  view: View;
  size: Size;
  part: MapPart | undefined;
}) {
  const { view, size, part } = props;
  const canvas = useRef<HTMLCanvasElement>(null);
  const { outlines, names } = useOutlines(view.zoom);
  const [isDark, setIsDark] = useState(false);
  const language = useLanguage(); // of the names

  useEffect(() => {
    const dark = window.matchMedia("(prefers-color-scheme: dark)");
    const look = () => {
      setIsDark(dark.matches);
    };
    look();
    dark.addEventListener("change", look);
    return () => {
      dark.removeEventListener("change", look);
    };
  }, []);

  useEffect(() => {
    const element = canvas.current;
    const context = element?.getContext("2d");
    if (!element || !context) return;
    // The browser resolves the colours for light and dark. See map.css for which is which.
    const style = getComputedStyle(element);
    const colours = {
      sea: style.backgroundColor,
      land: style.fill,
      border: style.stroke,
      text: style.color,
      font: style.fontFamily,
    };
    const frame = requestAnimationFrame(() => {
      const sharp = window.devicePixelRatio || 1;
      const [width, height] = [size.width * sharp, size.height * sharp];
      if (element.width !== width) element.width = width;
      if (element.height !== height) element.height = height;
      context.setTransform(sharp, 0, 0, sharp, 0, 0);
      const none = { land: [], lakes: [], borders: [], names: [] };
      drawMap(
        ...([context, view, size, outlines ?? none, names, part] as const),
        ...([colours, countryName] as const),
      );
    });
    return () => {
      cancelAnimationFrame(frame);
    };
  }, [view, size, part, outlines, names, isDark, language]);

  return <canvas ref={canvas} aria-hidden="true" />;
}
