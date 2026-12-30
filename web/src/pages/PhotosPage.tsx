import { useCallback, useEffect, useRef, useState } from "react";
import {
  type Account,
  deleteUpload,
  getNeighbours,
  getPhotos,
  getProgress,
  getUploads,
  type PhotoPage,
  previewAddress,
  RequestFailed,
  type ScanProgress,
  type Upload,
  uploadPhoto,
  type Uploads,
} from "../api";
import { Dialog } from "../parts/Dialog";
import { FaceLink } from "../parts/FaceLink";
import { Form } from "../parts/Form";
import { Page } from "../parts/Page";
import { PhotoGrid } from "../parts/PhotoGrid";
import { photoName } from "../parts/photoName";
import { PhotoViewer } from "../parts/PhotoViewer";
import { ScanStatus } from "../parts/ScanStatus";
import { useMessage } from "../parts/useMessage";
import { useRepeat } from "../parts/useRepeat";
import { useViewer } from "../parts/useViewer";
import { text } from "../text/en";

const PHOTO_KINDS =
  "image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif";
const LARGEST = 300 * 1024 * 1024; // the same limit as on the server

const PHOTOS_ON_A_PAGE = 60; // what the server gives

function describeState(upload: Upload): string {
  if (upload.state !== "skipped" || !upload.reason)
    return text.scanStates[upload.state];
  return text.skippedBecause(
    text.skipReasons[upload.reason] ?? text.skippedForUnknownReason,
  );
}

const nameOf = (upload: Upload) => photoName(upload.name, upload.taken_at);

interface Problem {
  id: number;
  name: string;
  reason: string;
}

/** Uploads the files one after another. New files can be added while it is busy. */
function useUploading(onChange: () => Promise<void>, onLoggedOut: () => void) {
  const [progress, setProgress] = useState({ done: 0, total: 0 });
  const [problems, setProblems] = useState<Problem[]>([]);
  const waiting = useRef<File[]>([]);
  const busy = useRef(false);
  const nextProblem = useRef(0);
  const showMessage = useMessage();

  const add = useCallback(
    async (files: File[]) => {
      if (files.length === 0) return;
      waiting.current.push(...files);
      setProgress(({ done, total }) => ({ done, total: total + files.length }));
      if (busy.current) return;

      busy.current = true;
      setProblems([]);
      let added = 0;
      let known = 0;
      for (;;) {
        const file = waiting.current.shift();
        if (!file) break;
        try {
          if (file.size > LARGEST) throw new RequestFailed(413);
          if (await uploadPhoto(file)) added++;
          else known++;
        } catch (error) {
          const status = error instanceof RequestFailed ? error.status : 0;
          if (status === 401) {
            waiting.current = [];
            onLoggedOut();
            return;
          }
          const reason = text.uploadProblems[status] ?? text.serverProblem;
          const id = nextProblem.current++;
          setProblems((earlier) => [
            ...earlier,
            { id, name: file.name, reason },
          ]);
        }
        setProgress(({ done, total }) => ({ done: done + 1, total }));
      }
      busy.current = false;
      setProgress({ done: 0, total: 0 });
      if (added + known > 0) showMessage(text.uploaded(added, known));
      await onChange();
    },
    [onChange, onLoggedOut, showMessage],
  );
  return { add, progress, problems };
}

/** Accepts files dropped anywhere on the page. Without this, the browser would open them. */
function useDroppedFiles(onFiles: (files: File[]) => void) {
  const [hovering, setHovering] = useState(false);
  useEffect(() => {
    const stop = new AbortController();
    const listen = { signal: stop.signal };
    const holdsFiles = (event: DragEvent) =>
      event.dataTransfer?.types.includes("Files") ?? false;

    function over(event: DragEvent) {
      if (!holdsFiles(event)) return;
      event.preventDefault();
      setHovering(true);
    }
    function leave(event: DragEvent) {
      if (!event.relatedTarget) setHovering(false);
    }
    function drop(event: DragEvent) {
      if (!holdsFiles(event)) return;
      event.preventDefault();
      setHovering(false);
      onFiles([...(event.dataTransfer?.files ?? [])]);
    }
    document.addEventListener("dragover", over, listen);
    document.addEventListener("dragleave", leave, listen);
    document.addEventListener("drop", drop, listen);
    return () => {
      stop.abort();
    };
  }, [onFiles]);
  return hovering;
}

/** The scanned photos, a page at a time. */
function ScannedPhotos(props: {
  page: PhotoPage;
  number: number;
  total: number;
  onNewer: () => void;
  onOlder: () => void;
}) {
  const { page, number } = props;
  const pages = Math.max(number, Math.ceil(props.total / PHOTOS_ON_A_PAGE));
  const isFirst = number === 1;
  return (
    <section>
      <h2>{text.scannedPhotos}</h2>
      <PhotoGrid
        photos={page.photos.map((photo) => ({
          id: photo.id,
          preview: previewAddress(photo.id),
          takenAt: photo.taken_at,
        }))}
      />
      {(!isFirst || page.has_older) && (
        <nav className="pages" aria-label={text.photoPages}>
          {/* Never disabled for real, because that would take the keyboard away from them. */}
          <button
            type="button"
            aria-disabled={isFirst}
            onClick={() => {
              if (!isFirst) props.onNewer();
            }}
          >
            {text.newerPhotos}
          </button>
          <span role="status">{text.photoPage(number, pages)}</span>
          <button
            type="button"
            aria-disabled={!page.has_older}
            onClick={() => {
              if (page.has_older) props.onOlder();
            }}
          >
            {text.olderPhotos}
          </button>
        </nav>
      )}
    </section>
  );
}

/** The photos next to the open one. Works for every photo, also when it is on another page. */
function useNeighbours(id: number | undefined, onLoggedOut: () => void) {
  const [found, setFound] = useState<{
    id: number;
    newer: number | null;
    older: number | null;
  }>();
  useEffect(() => {
    if (id === undefined) return;
    let current = true;
    getNeighbours(id).then(
      (neighbours) => {
        if (current) setFound({ id, ...neighbours });
      },
      (error: unknown) => {
        if (error instanceof RequestFailed && error.status === 401)
          onLoggedOut();
      },
    );
    return () => {
      current = false;
    };
  }, [id, onLoggedOut]);
  return found && found.id === id ? found : undefined;
}

export function PhotosPage(props: {
  account: Account;
  onLoggedOut: () => void;
}) {
  const { onLoggedOut } = props;
  const [uploads, setUploads] = useState<Uploads>();
  const [progress, setProgress] = useState<ScanProgress>();
  const [photos, setPhotos] = useState<PhotoPage>();
  // The last photo of each page before this one. Empty on the first page.
  const [pagesBefore, setPagesBefore] = useState<number[]>([]);
  const newestLook = useRef(0);
  const [failed, setFailed] = useState(false);
  const [deleting, setDeleting] = useState<Upload>();
  const showMessage = useMessage();
  const viewer = useViewer("/", "/photos");
  const neighbours = useNeighbours(viewer.id, onLoggedOut);

  const look = useCallback(async () => {
    const number = ++newestLook.current;
    try {
      // The progress first: when it says that all is done, the lists that follow are complete.
      const nextProgress = await getProgress();
      const [nextUploads, nextPhotos] = await Promise.all([
        getUploads(),
        getPhotos(pagesBefore.at(-1)),
      ]);
      if (number !== newestLook.current) return; // a later look knows better
      setProgress(nextProgress);
      setUploads(nextUploads);
      setPhotos(nextPhotos);
      setFailed(false);
      // Everything on this page was deleted.
      if (nextPhotos.photos.length === 0 && pagesBefore.length > 0)
        setPagesBefore([]);
    } catch (error) {
      if (number !== newestLook.current) return;
      if (error instanceof RequestFailed && error.status === 401) onLoggedOut();
      else setFailed(true);
    }
  }, [onLoggedOut, pagesBefore]);
  useEffect(() => {
    void Promise.resolve().then(look);
  }, [look]);
  // Uploading can take long, and the page to show can change before it ends.
  const newestLookFunction = useRef(look);
  useEffect(() => {
    newestLookFunction.current = look;
  }, [look]);
  const lookNow = useCallback(() => newestLookFunction.current(), []);

  const {
    add,
    progress: uploading,
    problems,
  } = useUploading(lookNow, onLoggedOut);
  const scanning = !!progress && (progress.waiting > 0 || progress.checking);
  useRepeat(look, scanning || uploading.total > 0);
  const addFiles = useCallback((files: File[]) => void add(files), [add]);
  const hovering = useDroppedFiles(addFiles);

  function showNewer() {
    setPagesBefore(pagesBefore.slice(0, -1));
  }

  function showOlder() {
    const last = photos?.photos.at(-1);
    // Not twice, when someone clicks again before the page has changed.
    if (last && last.id !== pagesBefore.at(-1))
      setPagesBefore([...pagesBefore, last.id]);
  }

  /** The list behind the viewer follows, so that closing it returns to the right place. */
  function moveTo(id: number) {
    const shown = photos?.photos ?? [];
    if (id < (viewer.id ?? 0)) {
      if (viewer.id === shown.at(-1)?.id && photos?.has_older) showOlder();
    } else if (viewer.id === shown[0]?.id && pagesBefore.length > 0) {
      showNewer();
    }
    viewer.move(id);
  }

  return (
    <Page title={text.photos}>
      {failed && (
        <p className="problem" role="alert">
          {text.serverProblem}
        </p>
      )}
      {progress && <ScanStatus progress={progress} />}
      <div className={hovering ? "drop hovering" : "drop"}>
        <label htmlFor="add-photos">{text.addPhotos}</label>
        <input
          id="add-photos"
          type="file"
          multiple
          accept={PHOTO_KINDS}
          aria-describedby="add-photos-hint add-photos-mac"
          onChange={(event) => {
            addFiles([...(event.target.files ?? [])]);
            event.target.value = ""; // so that the same file can be chosen again
          }}
        />
        <small id="add-photos-hint">{text.addPhotosHint}</small>
        <small id="add-photos-mac">{text.addPhotosFromMac}</small>
        <p role="status">
          {uploading.total > 0 &&
            text.uploading(uploading.done + 1, uploading.total)}
        </p>
      </div>
      {problems.length > 0 && (
        <section role="alert">
          <h2>{text.notUploaded(problems.length)}</h2>
          <ul className="files">
            {problems.map((problem) => (
              <li key={problem.id}>
                <span className="path">{problem.name}</span>
                <span>{problem.reason}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {photos && progress && photos.photos.length > 0 && (
        <ScannedPhotos
          page={photos}
          number={pagesBefore.length + 1}
          total={progress.photos}
          onNewer={showNewer}
          onOlder={showOlder}
        />
      )}
      {uploads && uploads.count > 0 && (
        <section>
          <h2>{text.uploadedPhotos(uploads.count)}</h2>
          {uploads.uploads.length < uploads.count && (
            <p>{text.onlyNewest(uploads.uploads.length)}</p>
          )}
          <ul className="files">
            {uploads.uploads.map((upload) => (
              <li key={upload.id}>
                <span className="path">{nameOf(upload)}</span>
                <span>{describeState(upload)}</span>
                {props.account.role === "owner" && (
                  <button
                    type="button"
                    aria-label={text.deletePhoto(nameOf(upload))}
                    onClick={() => {
                      setDeleting(upload);
                    }}
                  >
                    {text.delete}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      {viewer.id !== undefined && (
        <PhotoViewer
          id={viewer.id}
          previous={neighbours?.newer}
          next={neighbours?.older}
          onMove={moveTo}
          onClose={viewer.close}
          onLoggedOut={onLoggedOut}
          faceActions={(face) => <FaceLink face={face} />}
        />
      )}
      {deleting && (
        <Dialog
          title={text.deleteTitle}
          onClose={() => {
            setDeleting(undefined);
          }}
        >
          <Form
            button={text.delete}
            reasons={{}}
            onSend={async () => {
              await deleteUpload(deleting.id);
              showMessage(text.deleted(nameOf(deleting)));
              setDeleting(undefined);
              await look();
            }}
            extraButton={
              <button
                type="button"
                onClick={() => {
                  setDeleting(undefined);
                }}
              >
                {text.cancel}
              </button>
            }
          >
            <p>{text.deleteExplanation(nameOf(deleting))}</p>
          </Form>
        </Dialog>
      )}
    </Page>
  );
}
