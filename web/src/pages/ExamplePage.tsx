import {
  type CSSProperties,
  useCallback,
  useEffect,
  useMemo,
  useState,
} from "react";
import {
  type ExamplePhoto,
  type FacePosition,
  findSimilarToExample,
  lookAtExample,
  RequestFailed,
  uploadPhoto,
} from "../api";
import { FaceLink } from "../parts/FaceLink";
import { Outlines } from "../parts/Outlines";
import { Page } from "../parts/Page";
import { LARGEST, PHOTO_KINDS } from "../parts/photoFiles";
import { PhotoViewer } from "../parts/PhotoViewer";
import { type PagePlace, SimilarPhotos } from "../parts/SimilarPhotos";
import { useDroppedFiles } from "../parts/useDroppedFiles";
import { useViewer } from "../parts/useViewer";
import { text } from "../text/en";

const ADDRESS = "/search/example";
const FIRST_PAGE: PagePlace = { query: "", before: [] };

const statusOf = (error: unknown) =>
  error instanceof RequestFailed ? error.status : 0;

/** Shows only the face, from the picture that the list around it holds. */
function cutOut(photo: ExamplePhoto, face: FacePosition): CSSProperties {
  const width = face.right - face.left;
  const height = face.bottom - face.top;
  const place = (start: number, size: number) =>
    `${String(size < 1 ? (start / (1 - size)) * 100 : 0)}%`;
  return {
    aspectRatio: (width * photo.width) / (height * photo.height),
    backgroundSize: `${String(100 / width)}% ${String(100 / height)}%`,
    backgroundPosition: `${place(face.left, width)} ${place(face.top, height)}`,
  };
}

/** The search itself. The vector and the page are only here, and nowhere in the address. */
function Similar(props: {
  photo: ExamplePhoto;
  face: number;
  onLoggedOut: () => void;
}) {
  const { photo, face } = props;
  const [place, setPlace] = useState(FIRST_PAGE);
  const find = useCallback(
    (query: string) =>
      findSimilarToExample(
        { model: photo.model, vector: photo.faces[face]?.vector ?? [] },
        query,
      ),
    [photo, face],
  );
  return (
    <SimilarPhotos
      find={find}
      place={place}
      onPlace={setPlace}
      address={ADDRESS}
      inHistory={false}
      onLoggedOut={props.onLoggedOut}
    />
  );
}

/** Adds the photo like any other upload, but only when someone asks for it. */
function AddToLibrary(props: { file: File; onLoggedOut: () => void }) {
  const [state, setState] = useState<"new" | "busy" | "added" | "known">("new");
  const [problem, setProblem] = useState("");

  async function add() {
    if (state !== "new") return;
    setState("busy");
    setProblem("");
    try {
      setState((await uploadPhoto(props.file)) ? "added" : "known");
    } catch (error) {
      const status = statusOf(error);
      if (status === 401) {
        props.onLoggedOut();
        return;
      }
      setProblem(text.uploadProblems[status] ?? text.serverProblem);
      setState("new");
    }
  }

  return (
    <>
      <p>{text.exampleNotKept}</p>
      {/* Never disabled for real, because that would take the keyboard away from it. */}
      <button
        type="button"
        aria-disabled={state !== "new"}
        onClick={() => void add()}
      >
        {text.addExample}
      </button>
      <p role="status">{state !== "new" && text.exampleStates[state]}</p>
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
    </>
  );
}

/** Everything about one photo from outside. All of it is gone when this disappears. */
function ChosenPhoto(props: { file: File; onLoggedOut: () => void }) {
  const { file, onLoggedOut } = props;
  const tooLarge = file.size > LARGEST;
  const [photo, setPhoto] = useState<ExamplePhoto>();
  const [problem, setProblem] = useState(
    tooLarge ? text.exampleProblems[413] : undefined,
  );
  const [chosen, setChosen] = useState<number>();

  useEffect(() => {
    if (tooLarge) return;
    // The server stops when nobody waits any more.
    const stop = new AbortController();
    lookAtExample(file, stop.signal).then(
      (found) => {
        if (stop.signal.aborted) return;
        setPhoto(found);
        if (found.faces.length === 1) setChosen(0);
      },
      (error: unknown) => {
        if (stop.signal.aborted) return;
        const status = statusOf(error);
        if (status === 401) onLoggedOut();
        else setProblem(text.exampleProblems[status] ?? text.serverProblem);
      },
    );
    return () => {
      stop.abort();
    };
  }, [file, tooLarge, onLoggedOut]);

  // Not a file of the browser, because browsers can write those to the disk.
  const picture = useMemo(
    () => photo && `data:image/jpeg;base64,${photo.preview}`,
    [photo],
  );

  return (
    <>
      <p role="status">
        {!photo && !problem && text.lookingForFaces}
        {photo && text.facesInExample(photo.faces.length)}
      </p>
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
      {photo && (
        <>
          <div className="example-photo">
            <div
              className="picture"
              style={
                {
                  "--width": photo.width,
                  "--height": photo.height,
                } as CSSProperties
              }
            >
              <img src={picture} alt={text.examplePhoto} />
              <Outlines faces={photo.faces} />
            </div>
          </div>
          {photo.faces.length > 1 && (
            <ul
              className="example-faces"
              aria-label={text.chooseFace}
              style={{ "--photo": `url(${picture ?? ""})` } as CSSProperties}
            >
              {photo.faces.map((face, index) => (
                // The faces of a photo never change places.
                <li key={index}>
                  <button
                    type="button"
                    aria-pressed={chosen === index}
                    onClick={() => {
                      setChosen(index);
                    }}
                  >
                    <span className="cut-out" style={cutOut(photo, face)} />
                    {text.faceNumber(index + 1)}
                  </button>
                </li>
              ))}
            </ul>
          )}
          <AddToLibrary file={file} onLoggedOut={onLoggedOut} />
          {chosen !== undefined && (
            <Similar
              key={chosen}
              photo={photo}
              face={chosen}
              onLoggedOut={onLoggedOut}
            />
          )}
        </>
      )}
    </>
  );
}

/**
 * Finds photos with a face from a photo outside the library. The photo, its faces and the search
 * are only in the memory of this page: not in the address, the history or the storage of the
 * browser. So they are gone after leaving or reloading it.
 */
export function ExamplePage(props: { onLoggedOut: () => void }) {
  const { onLoggedOut } = props;
  const [choice, setChoice] = useState<{ file: File; turn: number }>();
  const viewer = useViewer(ADDRESS, `${ADDRESS}/photos`);
  const choose = useCallback(([file]: File[]) => {
    if (file) setChoice((last) => ({ file, turn: (last?.turn ?? 0) + 1 }));
  }, []);
  const hovering = useDroppedFiles(choose);

  return (
    <Page title={text.searchWithPhoto}>
      <p>{text.exampleIntroduction}</p>
      <div className={hovering ? "drop hovering" : "drop"}>
        <label htmlFor="example">{text.chooseExample}</label>
        <input
          id="example"
          type="file"
          accept={PHOTO_KINDS}
          aria-describedby="example-hint"
          onChange={(event) => {
            choose([...(event.target.files ?? [])]);
            event.target.value = ""; // so that the same file can be chosen again
          }}
        />
        <small id="example-hint">{text.chooseExampleHint}</small>
      </div>
      {choice && (
        <ChosenPhoto
          key={choice.turn}
          file={choice.file}
          onLoggedOut={onLoggedOut}
        />
      )}
      {/* After reloading, an open result is still there, but the search is not. */}
      {!choice && viewer.id !== undefined && (
        <PhotoViewer
          id={viewer.id}
          previous={null}
          next={null}
          onMove={viewer.move}
          onClose={viewer.close}
          onLoggedOut={onLoggedOut}
          faceActions={(face) => <FaceLink face={face} />}
        />
      )}
    </Page>
  );
}
