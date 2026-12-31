import { useEffect, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router";
import { type Account, countQuestions, logOut, RequestFailed } from "../api";
import { text } from "../text/en";
import { ChangePassword } from "./ChangePassword";
import { useMessage, useUndone } from "./useMessage";

/** What surrounds every page after logging in. */
export function Layout(props: { account: Account; onLoggedOut: () => void }) {
  const [changingPassword, setChangingPassword] = useState(false);
  const [openQuestions, setOpenQuestions] = useState(0);
  const { pathname } = useLocation();
  const showMessage = useMessage();
  const undone = useUndone();

  // Once for each page someone opens. The page with the questions tells the number by itself.
  useEffect(() => {
    if (pathname === "/questions") return;
    let isOld = false;
    countQuestions().then(
      (open) => {
        if (!isOld) setOpenQuestions(open);
      },
      () => {
        // Not worth a message. The page itself says when the app cannot be reached.
      },
    );
    return () => {
      isOld = true;
    };
  }, [pathname, undone]);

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
    // Someone else may log in next, and should not start on the page of this person.
    window.history.replaceState(null, "", "/");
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
          <NavLink to="/people">{text.people}</NavLink>
          <NavLink to="/search">{text.search}</NavLink>
          <NavLink to="/location">{text.location}</NavLink>
          <NavLink to="/questions">{text.questionsLink(openQuestions)}</NavLink>
          {props.account.role === "owner" && (
            <>
              <NavLink to="/folder">{text.folder}</NavLink>
              <NavLink to="/accounts">{text.accounts}</NavLink>
            </>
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
        <Outlet context={setOpenQuestions} />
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
        <br />
        {/* A file that the build makes, see licences.ts. */}
        <a href="/licences.txt">{text.softwareLicences}</a>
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
