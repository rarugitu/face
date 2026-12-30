import { Link } from "react-router";
import type { FaceDetails } from "../api";
import { text } from "../text/en";

/** From a face in the viewer to the page of its person or group. */
export function FaceLink(props: { face: FaceDetails }) {
  const { person } = props.face;
  if (!person) return null;
  return (
    <Link to={`/people/${String(person.id)}`}>
      {person.name ? text.aboutPerson(person.name) : text.nameThisFace}
    </Link>
  );
}
