import type { FacePosition } from "../api";
import "./viewer.css";

const percent = (part: number) => `${String(part * 100)}%`;

/** Frames around the faces. Screen readers get the same names from a list of the faces. */
export function Outlines(props: {
  faces: FacePosition[];
  /** Faces without a name get their number. */
  names?: (string | null | undefined)[];
}) {
  return (
    <div className="outlines" aria-hidden="true">
      {props.faces.map((face, index) => (
        <div
          // The faces of a photo never change places.
          key={index}
          className={face.bottom > 0.85 ? "outline low" : "outline"}
          style={{
            left: percent(face.left),
            top: percent(face.top),
            width: percent(face.right - face.left),
            height: percent(face.bottom - face.top),
          }}
        >
          <span>{props.names?.[index] ?? index + 1}</span>
        </div>
      ))}
    </div>
  );
}
