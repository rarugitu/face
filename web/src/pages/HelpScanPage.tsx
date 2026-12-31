import { useCallback, useEffect, useRef, useState } from "react";
import {
  allowHelper,
  endHelper,
  getHelpers,
  type HelperList,
  RequestFailed,
} from "../api";
import { Field, Form } from "../parts/Form";
import { Page } from "../parts/Page";
import { useMessage } from "../parts/useMessage";
import { useRepeat } from "../parts/useRepeat";
import { text } from "../text/en";

/** Where the owner allows a command on another computer to help with scanning, and ends that. */
export function HelpScanPage(props: {
  iam: string | null;
  onLoggedOut: () => void;
}) {
  const { iam, onLoggedOut } = props;
  const [list, setList] = useState<HelperList>();
  const [failed, setFailed] = useState(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const showMessage = useMessage();

  /** False when the login has ended. */
  const unlessLoggedOut = useCallback(
    async (work: () => Promise<void>) => {
      try {
        await work();
        return true;
      } catch (error) {
        if (!(error instanceof RequestFailed) || error.status !== 401)
          throw error;
        onLoggedOut();
        return false;
      }
    },
    [onLoggedOut],
  );

  const look = useCallback(async () => {
    try {
      await unlessLoggedOut(async () => {
        setList(await getHelpers());
      });
      setFailed(false);
    } catch {
      setFailed(true);
    }
  }, [unlessLoggedOut]);
  useEffect(() => {
    // A promise, so that nothing changes while React is still drawing the page.
    if (iam) void Promise.resolve().then(look);
  }, [iam, look]);
  // The command fetches its permission a moment after the owner gave it, and can end by itself.
  useRepeat(look, list !== undefined);

  async function end(id: number) {
    try {
      if (!(await unlessLoggedOut(() => endHelper(id)))) return;
      showMessage(text.helperEnded);
    } catch {
      showMessage(text.serverProblem);
      return;
    }
    await look();
    // The button is gone.
    heading.current?.focus();
  }

  if (!iam)
    return (
      <Page title={text.helpScan}>
        <p>{text.helpWithoutIam}</p>
      </Page>
    );
  return (
    <Page title={text.helpScan}>
      <p>{text.helpScanExplanation}</p>
      {failed && (
        <p className="problem" role="alert">
          {text.serverProblem}
        </p>
      )}
      {list && !list.may_allow && (
        <>
          <p>{text.helpNeedsIam}</p>
          <p>
            {/* A plain link, because the server answers it. */}
            <a className="button main" href="/api/login/iam?to=help-scan">
              {text.loginWithIam}
            </a>
          </p>
        </>
      )}
      {list?.may_allow && (
        <>
          <p>{text.helpScanWarning}</p>
          <Form
            button={text.helpAllow}
            reasons={{ 404: text.helpCodeWrong, 422: text.helpCodeWrong }}
            onSend={async (value) => {
              const allowed = () => allowHelper(value("code"));
              if (!(await unlessLoggedOut(allowed))) return;
              showMessage(text.helpAllowed);
            }}
          >
            <Field
              label={text.helpCode}
              name="code"
              autoComplete="off"
              maxLength={20}
            />
          </Form>
        </>
      )}
      {list && (
        <section>
          <h2 ref={heading} tabIndex={-1}>
            {text.helpers(list.helpers.length)}
          </h2>
          {list.helpers.length === 0 && <p>{text.noHelpers}</p>}
          <ul className="files">
            {list.helpers.map(({ id, started_at, expires_at }) => (
              <li key={id}>
                <span className="path">
                  {text.helperTimes(started_at, expires_at)}
                </span>
                <button
                  type="button"
                  aria-label={text.helperEndOf(started_at)}
                  onClick={() => void end(id)}
                >
                  {text.helperEnd}
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
    </Page>
  );
}
