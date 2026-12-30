import { Link } from "react-router";
import type { FaceDetails } from "../api";
import { text } from "../text/en";

/** From a face in the viewer to its person or group, and to photos with similar faces. */
export function FaceLink(props: { face: FaceDetails }) {
  const { id, person } = props.face;
  return (
    <span className="face-links">
      {person && (
        <Link to={`/people/${String(person.id)}`}>
          {person.name ? text.aboutPerson(person.name) : text.nameThisFace}
        </Link>
      )}
      <Link to={`/search/face/${String(id)}`}>{text.findSimilar}</Link>
    </span>
  );
}
