import { useRef, useState } from "react";
import {
  type DifferentPhoto,
  notTheSamePicture,
  type PhotoCopy,
  type PhotoDetails,
  previewAddress,
  RequestFailed,
  undoDifferent,
} from "../api";
import { language, text } from "../text";
import { describeFolder, formatOf } from "./describePhoto";
import { useMayChange } from "./mayChange";

const timeOf = (at: string) =>
  new Date(at).toLocaleString(language, {
    dateStyle: "medium",
    timeStyle: "short",
  });

function describeCopy(copy: PhotoCopy): string {
  const size = text.pixels(copy.width, copy.height);
  const format = formatOf(copy.files[0]?.name);
  return format ? `${size}, ${format}` : size;
}

/**
 * Other sizes and formats of the same picture, which lists leave out. People can say that one is
 * really another picture, and undo that.
 */
export function PhotoCopies(props: {
  photo: PhotoDetails;
  onOpen: (id: number) => void;
  onChange: () => void;
}) {
  const { photo, onOpen, onChange } = props;
  const mayChange = useMayChange();
  const [message, setMessage] = useState("");
  const [problem, setProblem] = useState<string>();
  const working = useRef(false);
  const status = useRef<HTMLParagraphElement>(null);

  async function change(send: () => Promise<void>, done: string) {
    if (working.current) return;
    working.current = true;
    setProblem(undefined);
    try {
      await send();
      setMessage(done);
      status.current?.focus(); // the button is about to disappear
      onChange();
    } catch (error) {
      if (!(error instanceof RequestFailed)) throw error;
      const isOld = [401, 403, 404].includes(error.status);
      setProblem(isOld ? text.copiesChanged : text.serverProblem);
      if (isOld) onChange(); // this also notices that the login has ended
    } finally {
      working.current = false;
    }
  }

  // The server separates a copy that is left out from the one that is shown.
  const separate = (copy: PhotoCopy) =>
    change(
      () => notTheSamePicture(copy.shown ? photo.id : copy.id),
      text.shownBoth,
    );
  const undo = (one: DifferentPhoto) =>
    change(() => undoDifferent(photo.id, one.said), text.differentUndone);

  const { copies, different } = photo;
  return (
    <div className="copies">
      {copies.length > 0 && (
        <>
          <h3>{text.copies}</h3>
          <p>{photo.shown ? text.shownOnce(copies.length) : text.hiddenCopy}</p>
          <ul>
            {copies.map((copy) => {
              const what = describeCopy(copy);
              return (
                <li key={copy.id}>
                  <button
                    type="button"
                    className="open"
                    onClick={() => {
                      onOpen(copy.id);
                    }}
                  >
                    <img
                      src={previewAddress(copy.id)}
                      alt={text.openCopy(what)}
                    />
                  </button>
                  <div>
                    {what}
                    {copy.shown && <small>{text.copyInLists}</small>}
                    {copy.files.map((file, index) => (
                      <small key={index} className="path">
                        {file.name}
                        <br />
                        {describeFolder(file.folder)}
                        {file.missing && (
                          <span className="problem">
                            <br />
                            {text.fileMissing}
                          </span>
                        )}
                      </small>
                    ))}
                    {mayChange && (
                      <button
                        type="button"
                        aria-label={text.notTheSameAs(what)}
                        onClick={() => void separate(copy)}
                      >
                        {text.notTheSame}
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
          {mayChange && <p className="hint">{text.notTheSameExplanation}</p>}
        </>
      )}
      <p role="status" ref={status} tabIndex={-1}>
        {message}
      </p>
      {problem && (
        <p className="problem" role="alert">
          {problem}
        </p>
      )}
      {different.length > 0 && (
        <>
          <h3>{text.differentPictures}</h3>
          <ul>
            {different.map((one) => {
              const what = text.saidDifferent(one, timeOf(one.at));
              return (
                <li key={one.said}>
                  <button
                    type="button"
                    className="open"
                    onClick={() => {
                      onOpen(one.photo_id);
                    }}
                  >
                    <img
                      src={previewAddress(one.photo_id)}
                      alt={text.openOther}
                    />
                  </button>
                  <div>
                    <small>{what}</small>
                    {one.may_undo && (
                      <button
                        type="button"
                        aria-label={text.undoWhat(what)}
                        onClick={() => void undo(one)}
                      >
                        {text.undo}
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        </>
      )}
    </div>
  );
}
