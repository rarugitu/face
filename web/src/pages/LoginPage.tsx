import { useEffect, useState } from "react";
import { type Account, logIn, type SessionState } from "../api";
import { Field, Form } from "../parts/Form";
import { LanguageChoice } from "../parts/LanguageChoice";
import { Page } from "../parts/Page";
import { text } from "../text";

function PasswordForm(props: { onLoggedIn: (account: Account) => void }) {
  return (
    <Form
      button={text.loginButton}
      reasons={{ 401: text.loginRefused, 422: text.loginRefused }}
      onSend={async (value) => {
        props.onLoggedIn(await logIn(value("name"), value("password")));
      }}
    >
      <Field
        label={text.name}
        name="name"
        autoComplete="username"
        maxLength={100}
      />
      <Field
        label={text.password}
        name="password"
        type="password"
        autoComplete="current-password"
        maxLength={200}
      />
    </Form>
  );
}

/** Why someone came back from iam without a login. The server puts it into the address. */
function readProblem(): string | undefined {
  const problem = new URLSearchParams(window.location.search).get("problem");
  if (window.location.pathname !== "/login") return undefined;
  return problem ?? undefined;
}

/** The page that someone wanted to open, if the server can lead back there. It knows only this one. */
const iamLink = () =>
  window.location.pathname === "/help-scan"
    ? "/api/login/iam?to=help-scan"
    : "/api/login/iam";

/** The links are plain ones, because the server answers the first, and the second starts anew. */
export function LoginPage(props: {
  session: SessionState;
  onLoggedIn: (account: Account) => void;
}) {
  const { iam, visitors_may_look } = props.session;
  const [problem] = useState(readProblem);
  useEffect(() => {
    // It should not come back after reloading the page.
    if (problem) window.history.replaceState(null, "", "/login");
  }, [problem]);
  return (
    <main className="narrow">
      <Page title={text.loginTitle}>
        {problem && (
          <p className="problem" role="alert">
            {text.iamProblems[problem] ?? text.iamProblems.failed}
          </p>
        )}
        {iam ? (
          <>
            <p>
              <a className="button main" href={iamLink()}>
                {text.loginWithIam}
              </a>
            </p>
            <p>{text.iamExplanation(iam)}</p>
            <details>
              <summary>{text.loginWithPassword}</summary>
              <p>{text.passwordExplanation}</p>
              <PasswordForm onLoggedIn={props.onLoggedIn} />
            </details>
          </>
        ) : (
          <PasswordForm onLoggedIn={props.onLoggedIn} />
        )}
        {visitors_may_look && (
          <p>
            <a href="/">{text.lookWithoutLogin}</a>
          </p>
        )}
      </Page>
      <LanguageChoice />
    </main>
  );
}
