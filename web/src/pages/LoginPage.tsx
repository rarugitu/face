import { type Account, logIn } from "../api";
import { Field, Form } from "../parts/Form";
import { Page } from "../parts/Page";
import { text } from "../text/en";

export function LoginPage(props: { onLoggedIn: (account: Account) => void }) {
  return (
    <main className="narrow">
      <Page title={text.loginTitle}>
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
        <p>{text.forgotPassword}</p>
      </Page>
    </main>
  );
}
