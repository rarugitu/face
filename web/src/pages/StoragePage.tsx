import { useEffect, useState } from "react";
import {
  type BackupState,
  getBackup,
  getSpace,
  RequestFailed,
  type Space,
} from "../api";
import { describeBackup } from "../parts/BackupWarning";
import { Page } from "../parts/Page";
import { text } from "../text/en";

const PARTS = ["folder", "uploads", "previews", "database"] as const;

/** The nightly backups, and how much space Face takes. */
export function StoragePage(props: { onLoggedOut: () => void }) {
  const { onLoggedOut } = props;
  const [state, setState] = useState<[BackupState, Space]>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    Promise.all([getBackup(), getSpace()]).then(setState, (error: unknown) => {
      if (error instanceof RequestFailed && error.status === 401) onLoggedOut();
      else setFailed(true);
    });
  }, [onLoggedOut]);

  if (!state)
    return (
      <Page title={text.storage}>
        {failed ? (
          <p className="problem" role="alert">
            {text.serverProblem}
          </p>
        ) : (
          <p>{text.loading}</p>
        )}
      </Page>
    );
  const [backup, space] = state;
  return (
    <Page title={text.storage}>
      <section>
        <h2>{text.nightlyBackup}</h2>
        {backup.nightly ? (
          <>
            <p>{text.backupExplanation}</p>
            <p className={backup.warning ? "problem" : undefined}>
              {describeBackup(backup)}
            </p>
          </>
        ) : (
          <p>{text.noNightlyBackup}</p>
        )}
      </section>
      <section>
        <h2>{text.spaceUsed}</h2>
        <ul>
          {PARTS.map((part) => {
            const bytes = space[part];
            const size =
              bytes === null ? text.spaceNotCounted : text.size(bytes);
            return <li key={part}>{`${text.spaceOf[part]}: ${size}`}</li>;
          })}
        </ul>
      </section>
    </Page>
  );
}
