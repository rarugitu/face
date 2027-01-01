import { useCallback, useMemo, useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { findSimilarToFace, type SimilarPhoto } from "../api";
import { describePhoto } from "../parts/describePhoto";
import { FacePicture } from "../parts/FacePicture";
import { useMayChange } from "../parts/mayChange";
import { clockTime } from "../parts/movieTimes";
import { Page } from "../parts/Page";
import { lastOf } from "../parts/searchAddress";
import { SimilarPhotos } from "../parts/SimilarPhotos";
import { useUndone } from "../parts/useMessage";
import { WhoIsFace } from "../parts/WhoIsFace";
import { text } from "../text";
import { NotFoundPage } from "./NotFoundPage";

/** Photos with faces that look like one in the library. The address holds the whole search. */
export function SimilarFacesPage(props: { onLoggedOut: () => void }) {
  const { faceId = "" } = useParams();
  if (!/^[1-9]\d{0,14}$/.test(faceId)) return <NotFoundPage />;
  // The key starts from nothing when someone goes on from one face to another.
  return (
    <OneFace key={faceId} id={Number(faceId)} onLoggedOut={props.onLoggedOut} />
  );
}

/** The most similar face of a photo, and whether it is the same person. */
function SimilarFace(props: {
  photo: SimilarPhoto;
  chosen: boolean;
  onChoose: (chosen: boolean) => void;
}) {
  const { face_id, person, seen_from_ms } = props.photo;
  return (
    <label className="similar-face">
      <input
        type="checkbox"
        checked={props.chosen}
        onChange={(event) => {
          props.onChoose(event.target.checked);
        }}
      />
      <FacePicture
        face={face_id}
        alt={text.similarFace(person?.name, describePhoto(props.photo))}
      />
      <span>
        {text.sameAsExample}
        {person && <small>{person.name}</small>}
        {seen_from_ms !== null && (
          <small>{text.fromTime(clockTime(seen_from_ms))}</small>
        )}
      </span>
    </label>
  );
}

function OneFace(props: { id: number; onLoggedOut: () => void }) {
  const { id } = props;
  const location = useLocation();
  const navigate = useNavigate();
  const address = `/search/face/${String(id)}`;
  const after = lastOf(new URLSearchParams(location.search), "after");
  // The browser keeps this with the page in its history. A shared address does not have it.
  const { before: kept } = (location.state ?? {}) as { before?: string[] };
  const pagesBefore = JSON.stringify(kept ?? null);
  const place = useMemo(
    () => ({
      query: after && new URLSearchParams({ after }).toString(),
      before: (JSON.parse(pagesBefore) as string[] | null) ?? undefined,
    }),
    [after, pagesBefore],
  );
  // Stays the same on all pages of the results.
  const [chosen, setChosen] = useState<ReadonlySet<number>>(new Set());
  const [changes, setChanges] = useState(0);
  const undone = useUndone();
  const mayChange = useMayChange();
  const find = useCallback(
    (query: string) => findSimilarToFace(id, query),
    [id],
  );

  return (
    <Page title={text.similarFaces}>
      <WhoIsFace
        id={id}
        others={[...chosen]}
        onSaved={() => {
          setChosen(new Set());
          setChanges((before) => before + 1);
        }}
        onLoggedOut={props.onLoggedOut}
      />
      <SimilarPhotos
        find={find}
        place={place}
        onPlace={({ query, before }) => {
          void navigate(
            { pathname: address, search: query },
            { state: before && { before } },
          );
        }}
        address={address}
        inHistory
        version={changes + undone}
        below={
          mayChange
            ? (photo) => (
                <SimilarFace
                  photo={photo}
                  chosen={chosen.has(photo.face_id)}
                  onChoose={(isChosen) => {
                    const next = new Set(chosen);
                    if (isChosen) next.add(photo.face_id);
                    else next.delete(photo.face_id);
                    setChosen(next);
                  }}
                />
              )
            : undefined
        }
        onLoggedOut={props.onLoggedOut}
      />
      <p>
        <Link to="/search/example">{text.searchWithPhoto}</Link>
      </p>
    </Page>
  );
}
