import { useEffect, useState } from "react";
import { Link } from "react-router";
import { type BackupState, getBackup } from "../api";
import { language, text } from "../text";

/** What is wrong with the nightly backups, and when the last good one was made. */
export function describeBackup(backup: BackupState): string {
  const { warning, problem, good_at, good_size } = backup;
  const parts: string[] = [];
  if (warning) parts.push(text.backupWarnings[warning]);
  if (problem) parts.push(text.backupProblems[problem]);
  if (good_at) {
    const time = new Date(good_at).toLocaleString(language, {
      dateStyle: "medium",
      timeStyle: "short",
    });
    parts.push(text.lastBackup(time));
    if (good_size !== null && !warning)
      parts.push(text.backupSize(text.size(good_size)));
  } else if (warning !== "never") parts.push(text.noGoodBackup);
  return parts.join(" ");
}

/** On every page of the owner, for as long as there is no good backup. */
export function BackupWarning(props: { pathname: string }) {
  const { pathname } = props;
  const [backup, setBackup] = useState<BackupState>();

  // Once for each page someone opens.
  useEffect(() => {
    let isOld = false;
    getBackup().then(
      (state) => {
        if (!isOld) setBackup(state);
      },
      () => {
        // The page itself says when the app cannot be reached.
      },
    );
    return () => {
      isOld = true;
    };
  }, [pathname]);

  if (!backup?.warning) return null;
  return (
    <p className="problem" role="status">
      {describeBackup(backup)} <Link to="/storage">{text.aboutBackup}</Link>
    </p>
  );
}
