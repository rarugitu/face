import { useCallback, useEffect, useRef, useState } from "react";
import {
  type Account,
  deleteUpload,
  getUploads,
  RequestFailed,
  type Upload,
  uploadPhoto,
  type Uploads,
} from "../api";
import { Dialog } from "../parts/Dialog";
import { Form } from "../parts/Form";
import { Page } from "../parts/Page";
import { photoName } from "../parts/photoName";
import { useMessage } from "../parts/useMessage";
import { text } from "../text/en";

const PHOTO_KINDS =
  "image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif";
const LARGEST = 300 * 1024 * 1024; // the same limit as on the server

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

export function PhotosPage(props: {
  account: Account;
  onLoggedOut: () => void;
}) {
  const { onLoggedOut } = props;
  const [uploads, setUploads] = useState<Uploads>();
  const [failed, setFailed] = useState(false);
  const [deleting, setDeleting] = useState<Upload>();
  const showMessage = useMessage();

  const look = useCallback(async () => {
    try {
      setUploads(await getUploads());
      setFailed(false);
    } catch (error) {
      if (error instanceof RequestFailed && error.status === 401) onLoggedOut();
      else setFailed(true);
    }
  }, [onLoggedOut]);
  useEffect(() => {
    void Promise.resolve().then(look);
  }, [look]);

  const { add, progress, problems } = useUploading(look, onLoggedOut);
  const addFiles = useCallback((files: File[]) => void add(files), [add]);
  const hovering = useDroppedFiles(addFiles);

  return (
    <Page title={text.photos}>
      <p>{text.photosAfterScan}</p>
      {failed && (
        <p className="problem" role="alert">
          {text.serverProblem}
        </p>
      )}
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
          {progress.total > 0 &&
            text.uploading(progress.done + 1, progress.total)}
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
                <span>{text.scanStates[upload.state]}</span>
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
