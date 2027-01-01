import { useCallback, useEffect, useState } from "react";
import {
  checkFolder,
  type FolderState,
  forgetFolder,
  getFolder,
  type GonePhoto,
  type OneFolder,
  removePhotos,
  RequestFailed,
} from "../api";
import { Dialog } from "../parts/Dialog";
import { FolderList } from "../parts/FolderList";
import { Form } from "../parts/Form";
import { Page } from "../parts/Page";
import { useMessage } from "../parts/useMessage";
import { useRepeat } from "../parts/useRepeat";
import { language, text } from "../text";
import { kindsOf } from "../text/kinds";

const countMovies = (photos: GonePhoto[]) =>
  photos.filter(({ kind }) => kind === "movie").length;

function describeState(folder: FolderState): string {
  if (folder.checking)
    return folder.several ? text.foldersChecking : text.folderChecking;
  if (!folder.checked_at) return text.folderNeverChecked;
  const time = new Date(folder.checked_at).toLocaleString(language, {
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
  const [removing, setRemoving] = useState<GonePhoto[]>();
  const [forgetting, setForgetting] = useState<OneFolder>();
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

  const photosWaiting = folder ? folder.waiting - folder.movies_waiting : 0;
  // A photo that has moved to another folder looks gone until that one was checked, too.
  const mayHaveMoved = !!folder?.several && folder.checking;

  return (
    <Page title={text.folder}>
      {failed && (
        <p className="problem" role="alert">
          {text.serverProblem}
        </p>
      )}
      {!folder && !failed && <p>{text.loading}</p>}
      {folder && !folder.connected && (
        <p>
          {folder.several ? text.foldersNotConnected : text.folderNotConnected}
        </p>
      )}
      {folder?.connected && (
        <>
          <p role="status">{describeState(folder)}</p>
          {folder.problem && !folder.checking && !folder.several && (
            <p className="problem">{text.folderProblems[folder.problem]}</p>
          )}
          <p>
            {text.folderFiles(folder.files, folder.waiting, folder.movies)}
            {photosWaiting > 0 && !folder.problem && folder.per_minute
              ? ` ${text.scanSpeed(folder.per_minute, photosWaiting)}`
              : ""}
            {folder.movies_waiting > 0 &&
              ` ${text.moviesWaiting(folder.movies_waiting, photosWaiting > 0)}`}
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
      {folder?.several && (
        <FolderList
          folders={folder.folders}
          mayRemove={!mayHaveMoved}
          onRemove={setForgetting}
        />
      )}
      {folder && folder.gone_count > 0 && (
        <section>
          <h2>{text.gonePhotos(folder.gone_count, folder.gone_movies)}</h2>
          <p>{text.goneExplanation}</p>
          {mayHaveMoved && <p>{text.goneWait}</p>}
          {folder.several && folder.problem && !folder.checking && (
            <p className="problem">{text.goneMaybeMoved}</p>
          )}
          {folder.gone.length < folder.gone_count && (
            <p>{text.onlyFirst(folder.gone.length)}</p>
          )}
          {!mayHaveMoved && (
            <button
              type="button"
              onClick={() => {
                setRemoving(folder.gone);
              }}
            >
              {text.removeAll}
            </button>
          )}
          <ul className="files">
            {folder.gone.map((photo) => (
              <li key={photo.id}>
                <span className="path">{photo.path ?? text.goneReplaced}</span>
                {!mayHaveMoved && (
                  <button
                    type="button"
                    aria-label={text.removePhoto(
                      photo.path ?? text.goneReplaced,
                    )}
                    onClick={() => {
                      setRemoving([photo]);
                    }}
                  >
                    {text.remove}
                  </button>
                )}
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
            reasons={{ 409: text.goneWait }}
            onSend={async () => {
              const removed = await removePhotos(removing.map(({ id }) => id));
              const kinds = kindsOf(removing.length, countMovies(removing));
              showMessage(text.removed(removed, kinds));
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
            <p>
              {text.removeExplanation(removing.length, countMovies(removing))}
            </p>
          </Form>
        </Dialog>
      )}
      {forgetting && (
        <Dialog
          title={text.removeFolderTitle(forgetting.name)}
          onClose={() => {
            setForgetting(undefined);
          }}
        >
          <Form
            button={text.remove}
            reasons={{ 409: text.folderIsBack, 423: text.goneWait }}
            onSend={async () => {
              const { id, only_here, only_here_movies } = forgetting;
              const kinds = kindsOf(only_here ?? 0, only_here_movies ?? 0);
              if (id !== null)
                showMessage(text.removed(await forgetFolder(id), kinds));
              setForgetting(undefined);
              await look();
            }}
            extraButton={
              <button
                type="button"
                onClick={() => {
                  setForgetting(undefined);
                }}
              >
                {text.cancel}
              </button>
            }
          >
            <p>
              {text.removeFolderExplanation(
                forgetting.only_here ?? 0,
                forgetting.only_here_movies ?? 0,
              )}
            </p>
          </Form>
        </Dialog>
      )}
    </Page>
  );
}
