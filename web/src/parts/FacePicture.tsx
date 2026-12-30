import { faceAddress } from "../api";

/** A face, or an empty square for someone without faces. */
export function FacePicture(props: { face: number | null; alt: string }) {
  if (props.face === null) return <div className="face" />;
  return (
    <img
      className="face"
      src={faceAddress(props.face)}
      alt={props.alt}
      loading="lazy"
    />
  );
}
