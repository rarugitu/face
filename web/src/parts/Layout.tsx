import { useState } from "react";
import { NavLink, Outlet } from "react-router";
import { type Account, logOut, RequestFailed } from "../api";
import { text } from "../text/en";
import { ChangePassword } from "./ChangePassword";
import { useMessage } from "./useMessage";

/** What surrounds every page after logging in. */
export function Layout(props: { account: Account; onLoggedOut: () => void }) {
  const [changingPassword, setChangingPassword] = useState(false);
  const showMessage = useMessage();

  async function leave() {
    try {
      await logOut();
    } catch (error) {
      const wasLoggedOut =
        error instanceof RequestFailed && error.status === 401;
      if (!wasLoggedOut) {
        showMessage(text.serverProblem);
        return;
      }
    }
    props.onLoggedOut();
  }

  return (
    <>
      <a className="skip" href="#content">
        {text.skipToContent}
      </a>
      <header>
        <strong>{text.appName}</strong>
        <nav aria-label={text.mainMenu}>
          <NavLink to="/">{text.photos}</NavLink>
          {props.account.role === "owner" && (
            <NavLink to="/folder">{text.folder}</NavLink>
          )}
        </nav>
        <span className="account">{props.account.name}</span>
        <button
          type="button"
          onClick={() => {
            setChangingPassword(true);
          }}
        >
          {text.changePassword}
        </button>
        <button type="button" onClick={() => void leave()}>
          {text.logOut}
        </button>
      </header>
      <main id="content" tabIndex={-1}>
        <Outlet />
      </main>
      <footer>
        {text.placeNamesFrom}{" "}
        <a href="https://www.geonames.org/" rel="noreferrer">
          {text.geoNames}
        </a>
        {", "}
        <a
          href="https://creativecommons.org/licenses/by/4.0/"
          rel="license noreferrer"
        >
          {text.placeNamesLicence}
        </a>
      </footer>
      {changingPassword && (
        <ChangePassword
          onClose={() => {
            setChangingPassword(false);
          }}
          onLoggedOut={props.onLoggedOut}
        />
      )}
    </>
  );
}
