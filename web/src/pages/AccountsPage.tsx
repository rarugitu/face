import { useCallback, useEffect, useId, useRef, useState } from "react";
import { Link } from "react-router";
import {
  getAccounts,
  letVisitorsLook,
  type ListedAccount,
  removeAccount,
  RequestFailed,
  type SessionState,
} from "../api";
import { Dialog } from "../parts/Dialog";
import { Form } from "../parts/Form";
import { Page } from "../parts/Page";
import { useMessage } from "../parts/useMessage";
import { text } from "../text/en";

/** Where the owner sees and removes the accounts of the family, and lets visitors look. */
export function AccountsPage(props: {
  session: SessionState;
  onVisitors: (mayLook: boolean) => void;
  onLoggedOut: () => void;
}) {
  const { session, onVisitors, onLoggedOut } = props;
  const [accounts, setAccounts] = useState<ListedAccount[]>();
  const [failed, setFailed] = useState(false);
  const [removing, setRemoving] = useState<ListedAccount>();
  const [busy, setBusy] = useState(false);
  const list = useRef<HTMLHeadingElement>(null);
  const hint = useId();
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

  async function letLook(mayLook: boolean) {
    if (busy) return;
    setBusy(true);
    try {
      await letVisitorsLook(mayLook);
      onVisitors(mayLook);
      showMessage(mayLook ? text.visitorsLetIn : text.visitorsKeptOut);
    } catch (error) {
      if (error instanceof RequestFailed && error.status === 401) onLoggedOut();
      else showMessage(text.serverProblem);
    } finally {
      setBusy(false);
    }
  }

  const close = () => {
    setRemoving(undefined);
  };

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
                <span>{text.accountStates[account.role]}</span>
                {account.role === "family" && (
                  <button
                    type="button"
                    aria-label={text.removeAccountOf(account.name)}
                    onClick={() => {
                      setRemoving(account);
                    }}
                  >
                    {text.removeAccount}
                  </button>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
      <section>
        <h2>{text.addAccount}</h2>
        {session.iam ? (
          <ol>
            {text.addAccountSteps(session.iam).map((step) => (
              <li key={step}>{step}</li>
            ))}
          </ol>
        ) : (
          <p>{text.noIam}</p>
        )}
      </section>
      <section>
        <h2>{text.visitors}</h2>
        <label className="choice">
          <input
            type="checkbox"
            checked={session.visitors_may_look}
            aria-describedby={hint}
            onChange={(event) => void letLook(event.target.checked)}
          />
          {text.visitorsMayLook}
        </label>
        <div id={hint}>
          <p>{text.visitorsExplanation}</p>
          <p>{text.visitorsWarning}</p>
        </div>
      </section>
      <section>
        <h2>{text.helpScan}</h2>
        <Link to="/help-scan">{text.toHelpScan}</Link>
      </section>
      {removing && (
        <Dialog title={text.removeAccountTitle(removing.name)} onClose={close}>
          <Form
            button={text.removeAccount}
            reasons={{ 404: text.accountGone }}
            onSend={async () => {
              try {
                await removeAccount(removing.id);
              } catch (error) {
                if (!(error instanceof RequestFailed) || error.status !== 401)
                  throw error;
                onLoggedOut();
                return;
              }
              showMessage(text.accountRemoved(removing.name));
              close();
              await look();
              // The button that opened this is gone.
              list.current?.focus();
            }}
            extraButton={
              <button type="button" onClick={close}>
                {text.cancel}
              </button>
            }
          >
            {text.removeAccountExplanation(removing.name).map((part) => (
              <p key={part}>{part}</p>
            ))}
          </Form>
        </Dialog>
      )}
    </Page>
  );
}
