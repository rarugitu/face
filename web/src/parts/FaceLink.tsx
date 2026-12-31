import { Link } from "react-router";
import type { FaceDetails } from "../api";
import { text } from "../text/en";
import { FaceHistory } from "./FaceHistory";
import { useMayChange } from "./mayChange";

/** From a face in the viewer to its person or group, to photos with similar faces, and its history. */
export function FaceLink(props: { face: FaceDetails; onChange: () => void }) {
  const { id, person } = props.face;
  const mayChange = useMayChange();
  return (
    <span className="face-links">
      {person && (
        <Link to={`/people/${String(person.id)}`}>
          {person.name
            ? text.aboutPerson(person.name)
            : mayChange
              ? text.nameThisFace
              : text.sameGroup}
        </Link>
      )}
      <Link to={`/search/face/${String(id)}`}>{text.findSimilar}</Link>
      {mayChange && <FaceHistory face={id} onChange={props.onChange} />}
    </span>
  );
}
