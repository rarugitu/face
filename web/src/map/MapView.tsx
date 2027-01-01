import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { type Area, type Circle, previewAddress } from "../api";
import type { Size } from "../parts/gestures";
import { text } from "../text";
import type { Kinds } from "../text/kinds";
import { MapCanvas } from "./MapCanvas";
import "./map.css";
import { useMapMoves } from "./useMapMoves";
import { useMapPart } from "./useMapPart";
import {
  fitView,
  isInBox,
  LARGEST_ZOOM,
  limitView,
  moveView,
  pointOf,
  smallestZoom,
  type View,
  zoomView,
} from "./view";

const STEP = 80; // pixels for each arrow key

/** Finds the photos of a circle again. */
export interface CircleId {
  zoom: number;
  column: number;
  row: number;
}

export const isSameCircle = (one: CircleId | undefined, other: CircleId) =>
  one?.zoom === other.zoom &&
  one.column === other.column &&
  one.row === other.row;

/** The map with its photos. Everything that can be done with a mouse has a button or a key too. */
export function MapView(props: {
  /** Undefined until someone moves the map. It then shows all of `area`. */
  view: View | undefined;
  area: Area | null;
  /** Holds all photos. Null when there are none, for the whole world. */
  all: Area | null;
  /** Where most of them are. */
  most: Area | undefined;
  /** What there is on it. */
  kinds: Kinds;
  chosen: CircleId | undefined;
  onView: (view: View) => void;
  onChoose: (circle: CircleId) => void;
  onLoggedOut: () => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const [size, setSize] = useState<Size>();
  useLayoutEffect(() => {
    const element = box.current;
    if (!element) return;
    const measure = () => {
      const { clientWidth: width, clientHeight: height } = element;
      setSize((last) =>
        last?.width === width && last.height === height
          ? last
          : { width, height },
      );
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, []);

  const view =
    size &&
    (props.view
      ? limitView(props.view, size)
      : fitView(
          props.area,
          size,
          props.area === props.all ? props.most : undefined,
        ));
  // Several movements can come before the page is drawn again, and each starts at the last one.
  const latest = useRef(view);
  useLayoutEffect(() => {
    latest.current = view;
  });
  function change(next: (view: View, size: Size) => View) {
    if (!latest.current || !size) return;
    latest.current = next(latest.current, size);
    props.onView(latest.current);
  }
  const zoom = (by: number) => {
    change((from, size) =>
      zoomView(from, by, { x: size.width / 2, y: size.height / 2 }, size),
    );
  };
  useMapMoves({
    area: box,
    onMove: (right, down) => {
      change((from, size) => moveView(from, -right, -down, size));
    },
    onZoom: (by, at) => {
      change((from, size) => zoomView(from, by, at, size));
    },
  });

  const map = useMapPart(
    view,
    size ?? { width: 0, height: 0 },
    props.onLoggedOut,
  );
  const shown =
    view && map.part
      ? map.part.circles
          .map((circle) => ({ circle, at: pointOf(circle, view, size) }))
          .filter(({ at }) => isInBox(at, size))
      : [];

  // A circle that had the focus can leave the map or become part of another one.
  const focused = useRef<Element>(null);
  useEffect(() => {
    const isGone = focused.current && !focused.current.isConnected;
    if (!isGone) return;
    focused.current = null;
    if (document.activeElement === document.body)
      box.current?.focus({ preventScroll: true });
  });

  function press(event: React.KeyboardEvent) {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const arrows: Record<string, [right: number, down: number]> = {
      ArrowLeft: [-STEP, 0],
      ArrowRight: [STEP, 0],
      ArrowUp: [0, -STEP],
      ArrowDown: [0, STEP],
    };
    const arrow = arrows[event.key];
    if (arrow) change((from, size) => moveView(from, ...arrow, size));
    else if (event.key === "+" || event.key === "=") zoom(1);
    else if (event.key === "-") zoom(-1);
    else return;
    event.preventDefault();
  }

  const isClosest = !!view && view.zoom >= LARGEST_ZOOM;
  const isFarthest = !!view && view.zoom <= smallestZoom(size) + 1e-6;
  const nameOf = ({ photos, movies, town }: Circle) =>
    text.photosNear(photos, town, movies);
  return (
    <div className="map-with-tools">
      {/* The keys only work in here. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <div
        ref={box}
        className="map"
        role="group"
        aria-label={text.map(props.kinds)}
        aria-describedby="map-keys"
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        onKeyDown={press}
        onFocus={(event) => {
          focused.current = event.target;
        }}
      >
        {view && <MapCanvas view={view} size={size} part={map.part} />}
        {shown.map(({ circle, at }) => {
          const { column, row, photos, photo_id } = circle;
          const id = { zoom: map.zoom, column, row };
          return (
            <button
              key={`${String(map.zoom)} ${String(column)} ${String(row)}`}
              type="button"
              className="circle"
              aria-label={nameOf(circle)}
              aria-current={isSameCircle(props.chosen, id)}
              style={{ translate: `${String(at.x)}px ${String(at.y)}px` }}
              onClick={() => {
                props.onChoose(id);
              }}
            >
              <img src={previewAddress(photo_id)} alt="" draggable={false} />
              <span>{text.numberOnMap(photos)}</span>
            </button>
          );
        })}
      </div>
      <div className="map-tools">
        {/* Never disabled for real, because that would take the keyboard away from them. */}
        <button
          type="button"
          aria-disabled={isClosest}
          onClick={() => {
            zoom(1);
          }}
        >
          {text.zoomIn}
        </button>
        <button
          type="button"
          aria-disabled={isFarthest}
          onClick={() => {
            zoom(-1);
          }}
        >
          {text.zoomOut}
        </button>
        <button
          type="button"
          onClick={() => {
            change((_, size) => fitView(props.all, size, props.most));
          }}
        >
          {text.showAllOnMap}
        </button>
        <span role="status">
          {map.part &&
            text.photosHere(
              shown.reduce((sum, { circle }) => sum + circle.photos, 0),
              shown.reduce((sum, { circle }) => sum + circle.movies, 0),
            )}
        </span>
      </div>
      {map.failed && (
        <p className="problem" role="alert">
          {text.serverProblem}{" "}
          <button type="button" onClick={map.again}>
            {text.tryAgain}
          </button>
        </p>
      )}
      <p id="map-keys" className="hint for-keys">
        {text.mapKeys}
      </p>
      <p className="hint for-fingers">{text.mapFingers}</p>
    </div>
  );
}
