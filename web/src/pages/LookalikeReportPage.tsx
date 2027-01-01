import { useCallback } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import {
  getLookalikeReport,
  previewAddress,
  reportAddress,
  type ReportedFile,
} from "../api";
import { Page } from "../parts/Page";
import { Pages } from "../parts/Pages";
import { useAnswer } from "../parts/useAnswer";
import { language, text } from "../text";
import { pageIn } from "./LookalikesPage";

const timeOf = (at: string) =>
  new Date(at).toLocaleString(language, {
    dateStyle: "medium",
    timeStyle: "short",
  });

function FileRow(props: { group: number; file: ReportedFile }) {
  const { file } = props;
  const photo = String(file.photo_id);
  return (
    <tr>
      <td>
        {file.favourite && (
          <>
            <span className="tick" aria-hidden="true">
              ✓
            </span>
            <span className="only-read">{text.lookalikes.stays}</span>
          </>
        )}
      </td>
      <td>
        <Link to={`/similar/${String(props.group)}/photos/${photo}`}>
          <img
            src={previewAddress(file.photo_id)}
            alt={text.lookalikes.openFile(file.path)}
            loading="lazy"
          />
        </Link>
      </td>
      <td className="path">
        {file.path}
        {file.uploaded && (
          <small>
            {file.favourite ? text.inUploads : text.lookalikes.deleteInFace}
          </small>
        )}
      </td>
      <td>{text.pixels(file.width, file.height)}</td>
      <td>{text.size(file.size)}</td>
      <td>{file.taken_at ? timeOf(file.taken_at) : text.withoutDate}</td>
    </tr>
  );
}

/** All files of the decided groups, for people who want to delete some of them. */
export function LookalikeReportPage(props: { onLoggedOut: () => void }) {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const page = pageIn(params);
  const ask = useCallback(() => getLookalikeReport(page), [page]);
  const { given, problem, look, isOld } = useAnswer(ask, props.onLoggedOut);
  const turnTo = (next: number) => {
    void navigate({ search: next > 1 ? `?page=${String(next)}` : "" });
  };
  const { columns, notes } = text.lookalikes;
  return (
    <Page title={text.lookalikes.reportTitle}>
      <p>
        <Link to="/similar">{text.lookalikes.toGroups}</Link>
      </p>
      {problem && (
        <>
          <p className="problem" role="alert">
            {text.serverProblem}
          </p>
          <button type="button" onClick={() => void look()}>
            {text.tryAgain}
          </button>
        </>
      )}
      {!given && !problem && <p role="status">{text.loading}</p>}
      {given?.groups === 0 && <p>{text.lookalikes.nothingToReport}</p>}
      {given && given.groups > 0 && (
        <div aria-busy={isOld}>
          <p>
            {text.lookalikes.totals(
              given.groups,
              given.files,
              given.others,
              text.size(given.others_size),
            )}{" "}
            {given.uploads > 0 &&
              text.lookalikes.uploadsAmongThem(given.uploads)}
          </p>
          <p>
            {given.checked_at
              ? text.lookalikes.checked(timeOf(given.checked_at))
              : text.lookalikes.neverChecked}
          </p>
          <p>
            <a className="button" href={reportAddress(language)} download>
              {text.lookalikes.download}
            </a>
          </p>
          <section>
            <h2>{text.lookalikes.notesTitle}</h2>
            <ul>
              {Object.entries(notes).map(([name, note]) => (
                <li key={name}>{note}</li>
              ))}
            </ul>
          </section>
          {given.items.length === 0 && !isOld && <p>{text.pageEmpty}</p>}
          {given.items.length > 0 && (
            <section>
              <h2 id="report-files">{text.lookalikes.table}</h2>
              {/* On phones, it scrolls sideways. Browsers need the tabIndex to do that with the
                  keyboard. */}
              <div
                className="report"
                role="region"
                aria-labelledby="report-files"
                // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
                tabIndex={0}
              >
                <table>
                  <thead>
                    <tr>
                      <th scope="col">{columns.stays}</th>
                      <th scope="col">{columns.picture}</th>
                      <th scope="col">{columns.file}</th>
                      <th scope="col">{columns.pixels}</th>
                      <th scope="col">{columns.size}</th>
                      <th scope="col">{columns.date}</th>
                    </tr>
                  </thead>
                  {given.items.map(({ photo_id, files }) => (
                    <tbody key={photo_id}>
                      <tr>
                        <th scope="rowgroup" colSpan={6}>
                          <Link to={`/similar/${String(photo_id)}`}>
                            {text.lookalikes.filesIn(
                              files.length,
                              new Set(files.map((file) => file.photo_id)).size,
                            )}
                          </Link>
                        </th>
                      </tr>
                      {files.map((file) => (
                        <FileRow key={file.id} group={photo_id} file={file} />
                      ))}
                    </tbody>
                  ))}
                </table>
              </div>
            </section>
          )}
          <Pages
            label={text.photoPages}
            number={page}
            total={Math.max(page, given.pages)}
            hasOlder={page < given.pages}
            newer={text.lookalikes.previousPage}
            older={text.lookalikes.nextPage}
            onNewer={() => {
              turnTo(Math.max(1, Math.min(page - 1, given.pages)));
            }}
            onOlder={() => {
              turnTo(page + 1);
            }}
          />
        </div>
      )}
    </Page>
  );
}
