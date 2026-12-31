import { useCallback, useEffect, useRef, useState } from "react";
import {
  createAccount,
  getAccounts,
  type ListedAccount,
  removeAccount,
  RequestFailed,
  resetPassword,
} from "../api";
import { Dialog } from "../parts/Dialog";
import { Field, Form } from "../parts/Form";
import { Page } from "../parts/Page";
import { useMessage } from "../parts/useMessage";
import { text } from "../text/en";

function describeState(account: ListedAccount): string {
  if (account.role === "owner") return text.accountStates.owner;
  return account.must_choose_password
    ? text.accountStates.new
    : text.accountStates.family;
}

/** Readable, because the owner has to pass it on. */
function FirstPassword() {
  return (
    <div className="first-password">
      <Field
        label={text.firstPassword}
        name="password"
        autoComplete="off"
        hint={text.firstPasswordHint}
        minLength={10}
        maxLength={200}
      />
    </div>
  );
}

/** Where the owner creates, resets and removes the accounts of the family. */
export function AccountsPage(props: { onLoggedOut: () => void }) {
  const { onLoggedOut } = props;
  const [accounts, setAccounts] = useState<ListedAccount[]>();
  const [failed, setFailed] = useState(false);
  const [asking, setAsking] = useState<{
    about: ListedAccount;
    to: "reset" | "remove";
  }>();
  const [created, setCreated] = useState(0);
  const list = useRef<HTMLHeadingElement>(null);
  const showMessage = useMessage();

  const look = useCallback(async () => {
    try {
      setAccounts(await getAccounts());
      setFailed(false);
    } catch (error) {
      if (error instanceof RequestFailed && error.status === 401) onLoggedOut();
      else setFailed(true);
    }
  }, [onLoggedOut]);
  useEffect(() => {
    // A promise, so that nothing changes while React is still drawing the page.
    void Promise.resolve().then(look);
  }, [look]);

  /** The form explains every other problem. */
  async function change(act: () => Promise<void>, message: string) {
    try {
      await act();
    } catch (error) {
      if (!(error instanceof RequestFailed) || error.status !== 401)
        throw error;
      onLoggedOut();
      return;
    }
    showMessage(message);
    setAsking(undefined);
    await look();
  }

  const close = () => {
    setAsking(undefined);
  };
  const cancel = (
    <button type="button" onClick={close}>
      {text.cancel}
    </button>
  );

  return (
    <Page title={text.accounts}>
      <p>{text.accountsExplanation}</p>
      {failed && (
        <p className="problem" role="alert">
          {text.serverProblem}
        </p>
      )}
      {accounts && (
        <section>
          <h2 ref={list} tabIndex={-1}>
            {text.accountList(accounts.length)}
          </h2>
          <ul className="files">
            {accounts.map((account) => (
              <li key={account.id}>
                <span className="path">{account.name}</span>
                <span>{describeState(account)}</span>
                {account.role === "family" && (
                  <>
                    <button
                      type="button"
                      aria-label={text.resetPasswordOf(account.name)}
                      onClick={() => {
                        setAsking({ about: account, to: "reset" });
                      }}
                    >
                      {text.resetPassword}
                    </button>
                    <button
                      type="button"
                      aria-label={text.removeAccountOf(account.name)}
                      onClick={() => {
                        setAsking({ about: account, to: "remove" });
                      }}
                    >
                      {text.removeAccount}
                    </button>
                  </>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      <section className="narrow-form">
        <h2>{text.addAccount}</h2>
        <Form
          button={text.createAccount}
          reasons={{ 409: text.accountNameTaken, 422: text.setupRefused }}
          onSend={async (value) => {
            const name = value("name").trim();
            await change(
              () => createAccount(name, value("password")),
              text.accountCreated(name),
            );
            setCreated((before) => before + 1);
          }}
        >
          {/* The key empties the fields for the next one. The button keeps the focus. */}
          <div key={created}>
            <Field
              label={text.name}
              name="name"
              autoComplete="off"
              maxLength={100}
            />
            <FirstPassword />
          </div>
        </Form>
      </section>
      {asking?.to === "reset" && (
        <Dialog title={text.resetPasswordOf(asking.about.name)} onClose={close}>
          <Form
            button={text.resetPassword}
            reasons={{ 404: text.accountGone, 422: text.setupRefused }}
            onSend={(value) =>
              change(
                () => resetPassword(asking.about.id, value("password")),
                text.passwordWasReset(asking.about.name),
              )
            }
            extraButton={cancel}
          >
            <p>{text.resetExplanation(asking.about.name)}</p>
            <FirstPassword />
          </Form>
        </Dialog>
      )}
      {asking?.to === "remove" && (
        <Dialog
          title={text.removeAccountTitle(asking.about.name)}
          onClose={close}
        >
          <Form
            button={text.removeAccount}
            reasons={{ 404: text.accountGone }}
            onSend={async () => {
              await change(
                () => removeAccount(asking.about.id),
                text.accountRemoved(asking.about.name),
              );
              // The button that opened this is gone.
              list.current?.focus();
            }}
            extraButton={cancel}
          >
            {text.removeAccountExplanation(asking.about.name).map((part) => (
              <p key={part}>{part}</p>
            ))}
          </Form>
        </Dialog>
      )}
    </Page>
  );
}
