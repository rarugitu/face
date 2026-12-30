import { useCallback, useMemo } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";
import { findSimilarToFace } from "../api";
import { FacePicture } from "../parts/FacePicture";
import { Page } from "../parts/Page";
import { lastOf } from "../parts/searchAddress";
import { SimilarPhotos } from "../parts/SimilarPhotos";
import { text } from "../text/en";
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
  const find = useCallback(
    (query: string) => findSimilarToFace(id, query),
    [id],
  );

  return (
    <Page title={text.similarFaces}>
      <div className="example-face">
        <FacePicture face={id} alt={text.exampleFace} />
      </div>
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
        onLoggedOut={props.onLoggedOut}
      />
      <p>
        <Link to="/search/example">{text.searchWithPhoto}</Link>
      </p>
    </Page>
  );
}
