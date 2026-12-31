import { type Account, chooseOwnPassword, logOut, RequestFailed } from "../api";
import { Form } from "../parts/Form";
import { NewPasswordFields, readNewPassword } from "../parts/NewPassword";
import { Page } from "../parts/Page";
import { text } from "../text/en";

/** Comes after logging in with a password from the owner, before anything else. */
export function ChoosePasswordPage(props: {
  account: Account;
  onChosen: (account: Account) => void;
  onLoggedOut: () => void;
}) {
  const { account, onChosen, onLoggedOut } = props;
  return (
    <main className="narrow">
      <Page title={text.choosePasswordTitle}>
        <p>{text.choosePasswordExplanation}</p>
        <Form
          button={text.choosePassword}
          reasons={{ 409: text.stillFirstPassword, 422: text.setupRefused }}
          onSend={async (value) => {
            try {
              await chooseOwnPassword(readNewPassword(value));
            } catch (error) {
              if (!(error instanceof RequestFailed) || error.status !== 401)
                throw error;
              onLoggedOut();
              return;
            }
            onChosen({ ...account, must_choose_password: false });
          }}
          extraButton={
            <button
              type="button"
              onClick={() => {
                // Without an answer, the browser still asks for the login the next time.
                void logOut().then(onLoggedOut, onLoggedOut);
              }}
            >
              {text.logOut}
            </button>
          }
        >
          <NewPasswordFields label={text.newPassword} />
        </Form>
      </Page>
    </main>
  );
}
