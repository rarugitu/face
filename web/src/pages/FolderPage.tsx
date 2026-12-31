import { useCallback, useEffect, useState } from "react";
import {
  checkFolder,
  type FolderState,
  getFolder,
  removePhotos,
  RequestFailed,
} from "../api";
import { Dialog } from "../parts/Dialog";
import { Form } from "../parts/Form";
import { Page } from "../parts/Page";
import { useMessage } from "../parts/useMessage";
import { useRepeat } from "../parts/useRepeat";
import { text } from "../text/en";

function describeState(folder: FolderState): string {
  if (folder.checking) return text.folderChecking;
  if (!folder.checked_at) return text.folderNeverChecked;
  const time = new Date(folder.checked_at).toLocaleString("en", {
    dateStyle: "medium",
    timeStyle: "short",
  });
  return text.folderChecked(time);
}

/** Shows the connected folder, and asks what to do with photos that are gone from it. */
export function FolderPage(props: { onLoggedOut: () => void }) {
  const { onLoggedOut } = props;
  const [folder, setFolder] = useState<FolderState>();
  const [failed, setFailed] = useState(false);
  const [removing, setRemoving] = useState<number[]>();
  const showMessage = useMessage();

  const look = useCallback(async () => {
    try {
      setFolder(await getFolder());
      setFailed(false);
    } catch (error) {
      if (error instanceof RequestFailed && error.status === 401) onLoggedOut();
      else setFailed(true);
    }
  }, [onLoggedOut]);

  useEffect(() => {
    // A promise, so that nothing changes while React is still drawing the page.
    void Promise.resolve().then(look);
  }, [look]);

  useRepeat(look, !!folder && (folder.checking || folder.waiting > 0));

  async function check() {
    try {
      await checkFolder();
    } catch {
      setFailed(true);
      return;
    }
    await look();
  }

  return (
    <Page title={text.folder}>
      {failed && (
        <p className="problem" role="alert">
          {text.serverProblem}
        </p>
      )}
      {!folder && !failed && <p>{text.loading}</p>}
      {folder && !folder.connected && <p>{text.folderNotConnected}</p>}
      {folder?.connected && (
        <>
          <p role="status">{describeState(folder)}</p>
          {folder.problem && !folder.checking && (
            <p className="problem">{text.folderProblems[folder.problem]}</p>
          )}
          <p>
            {text.folderFiles(folder.files, folder.waiting)}
            {folder.waiting > 0 && !folder.problem && folder.per_minute
              ? ` ${text.scanSpeed(folder.per_minute, folder.waiting)}`
              : ""}
          </p>
          <button
            type="button"
            className="main"
            aria-disabled={folder.checking}
            onClick={() => {
              if (!folder.checking) void check();
            }}
          >
            {text.checkFolder}
          </button>
        </>
      )}
      {folder && folder.gone_count > 0 && (
        <section>
          <h2>{text.gonePhotos(folder.gone_count)}</h2>
          <p>{text.goneExplanation}</p>
          {folder.gone.length < folder.gone_count && (
            <p>{text.onlyFirst(folder.gone.length)}</p>
          )}
          <button
            type="button"
            onClick={() => {
              setRemoving(folder.gone.map((photo) => photo.id));
            }}
          >
            {text.removeAll}
          </button>
          <ul className="files">
            {folder.gone.map((photo) => (
              <li key={photo.id}>
                <span className="path">{photo.path ?? text.goneReplaced}</span>
                <button
                  type="button"
                  aria-label={text.removePhoto(photo.path ?? text.goneReplaced)}
                  onClick={() => {
                    setRemoving([photo.id]);
                  }}
                >
                  {text.remove}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {folder && folder.skipped_count > 0 && (
        <details>
          <summary>{text.skippedFiles(folder.skipped_count)}</summary>
          {folder.skipped.length < folder.skipped_count && (
            <p>{text.onlyFirst(folder.skipped.length)}</p>
          )}
          <ul className="files">
            {folder.skipped.map((file) => (
              <li key={file.path}>
                <span className="path">{file.path}</span>
                <span>
                  {text.skipReasons[file.reason] ??
                    text.skippedForUnknownReason}
                </span>
              </li>
            ))}
          </ul>
        </details>
      )}
      {removing && (
        <Dialog
          title={text.removeTitle}
          onClose={() => {
            setRemoving(undefined);
          }}
        >
          <Form
            button={text.remove}
            reasons={{}}
            onSend={async () => {
              const removed = await removePhotos(removing);
              showMessage(text.removed(removed));
              setRemoving(undefined);
              await look();
            }}
            extraButton={
              <button
                type="button"
                onClick={() => {
                  setRemoving(undefined);
                }}
              >
                {text.cancel}
              </button>
            }
          >
            <p>{text.removeExplanation(removing.length)}</p>
          </Form>
        </Dialog>
      )}
    </Page>
  );
}
