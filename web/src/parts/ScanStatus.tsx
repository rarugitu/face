import { useId } from "react";
import type { ScanProgress } from "../api";
import { text } from "../text";
import { useMayChange } from "./mayChange";

/** How far the scan is, and what it has found so far. */
export function ScanStatus(props: { progress: ScanProgress }) {
  const { total, waiting, skipped, photos, faces, problem, per_minute } =
    props.progress;
  // Nobody knows how long a movie takes before it is open.
  const movies = props.progress.movies_waiting;
  const photosWaiting = waiting - movies;
  const names = props.progress.problem_folders;
  const mayChange = useMayChange();
  const label = useId();
  const numbers = useId();
  const scanning = waiting > 0;
  if (total === 0 && photos === 0)
    return <p>{mayChange ? text.noPhotos : text.noPhotosForVisitors}</p>;
  return (
    <section>
      {/* Read aloud when a scan starts and ends. The numbers are not, because they keep changing. */}
      <p role="status" id={label}>
        {scanning ? text.scanning : text.scanFinished}
      </p>
      {scanning && (
        <progress
          aria-labelledby={label}
          aria-describedby={numbers}
          value={total - waiting}
          max={total}
        />
      )}
      <p id={numbers}>
        {scanning && `${text.scanned(total - waiting, total)} `}
        {photosWaiting > 0 && !problem && per_minute
          ? `${text.scanSpeed(per_minute, photosWaiting)} `
          : ""}
        {movies > 0 && `${text.moviesWaiting(movies, photosWaiting > 0)} `}
        {text.found(photos, faces)}
        {skipped > 0 && ` ${text.skippedPhotos(skipped)}`}
      </p>
      {scanning && problem && (
        <p className="problem">
          {names.length > 0
            ? text.problemFolders(names)
            : text.folderProblems[problem]}
        </p>
      )}
    </section>
  );
}
