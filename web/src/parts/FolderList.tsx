import type { OneFolder } from "../api";
import { text } from "../text";

function describeProblem(folder: OneFolder): string | undefined {
  if (!folder.problem || folder.checking) return undefined;
  if (folder.problem === "empty" && folder.files === 0)
    return text.oneFolderProblems.alwaysEmpty;
  return text.oneFolderProblems[folder.problem];
}

/** Several photo folders, each with what is wrong with it. */
export function FolderList(props: {
  folders: OneFolder[];
  mayRemove: boolean;
  onRemove: (folder: OneFolder) => void;
}) {
  const connected = props.folders.filter((folder) => folder.connected);
  const old = props.folders.filter((folder) => !folder.connected);
  return (
    <>
      {connected.length > 0 && (
        <section>
          <h2>{text.allFolders}</h2>
          <ul className="folders">
            {connected.map((folder) => {
              const problem = describeProblem(folder);
              return (
                <li key={folder.name}>
                  <strong className="path">{folder.name}</strong>
                  <span>
                    {text.oneFolderFiles(
                      folder.files,
                      folder.waiting,
                      folder.movies,
                    )}
                    {folder.checking && ` ${text.oneFolderChecking}`}
                  </span>
                  {problem && <span className="problem">{problem}</span>}
                </li>
              );
            })}
          </ul>
        </section>
      )}
      {old.length > 0 && (
        <section>
          <h2>{text.oldFolders}</h2>
          <p>{text.oldFoldersExplanation}</p>
          {!props.mayRemove && <p>{text.goneWait}</p>}
          <ul className="files">
            {old.map((folder) => (
              <li key={folder.name}>
                <span>
                  <strong className="path">{folder.name}</strong>{" "}
                  {text.onlyHere(
                    folder.only_here ?? 0,
                    folder.only_here_movies ?? 0,
                  )}
                </span>
                {props.mayRemove && (
                  <button
                    type="button"
                    aria-label={text.removeFolder(folder.name)}
                    onClick={() => {
                      props.onRemove(folder);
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
    </>
  );
}
