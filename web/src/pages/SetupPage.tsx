import { type Account, setUp } from "../api";
import { Field, Form } from "../parts/Form";
import { NewPasswordFields, readNewPassword } from "../parts/NewPassword";
import { Page } from "../parts/Page";
import { text } from "../text/en";

/** The very first page, where the owner makes their account. */
export function SetupPage(props: { onLoggedIn: (account: Account) => void }) {
  return (
    <main className="narrow">
      <Page title={text.setupTitle}>
        <p>{text.setupIntroduction}</p>
        <Form
          button={text.setupButton}
          reasons={{ 409: text.setupAlreadyDone, 422: text.setupRefused }}
          onSend={async (value) => {
            props.onLoggedIn(
              await setUp(value("name"), readNewPassword(value)),
            );
          }}
        >
          <Field
            label={text.name}
            name="name"
            autoComplete="username"
            maxLength={100}
          />
          <NewPasswordFields label={text.password} />
        </Form>
      </Page>
    </main>
  );
}
