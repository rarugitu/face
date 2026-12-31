import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router";
import { type Account, getSession, type SessionState } from "./api";
import { AccountsPage } from "./pages/AccountsPage";
import { ChoosePasswordPage } from "./pages/ChoosePasswordPage";
import { ExamplePage } from "./pages/ExamplePage";
import { FolderPage } from "./pages/FolderPage";
import { LocationPage } from "./pages/LocationPage";
import { LoginPage } from "./pages/LoginPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { OnlyOwnerPage } from "./pages/OnlyOwnerPage";
import { PeoplePage } from "./pages/PeoplePage";
import { PersonPage } from "./pages/PersonPage";
import { PhotosPage } from "./pages/PhotosPage";
import { QuestionsPage } from "./pages/QuestionsPage";
import { SearchPage } from "./pages/SearchPage";
import { SetupPage } from "./pages/SetupPage";
import { SimilarFacesPage } from "./pages/SimilarFacesPage";
import { Layout } from "./parts/Layout";
import { Messages } from "./parts/Messages";
import { text } from "./text/en";

export function App() {
  const [session, setSession] = useState<SessionState | "loading" | "problem">(
    "loading",
  );

  const load = useCallback(() => {
    getSession().then(setSession, () => {
      setSession("problem");
    });
  }, []);
  useEffect(load, [load]);

  function logIn(account: Account) {
    setSession({ needs_setup: false, account });
  }

  function logOut() {
    setSession({ needs_setup: false, account: null });
  }

  if (session === "loading") {
    return (
      <main className="narrow">
        <p role="status">{text.loading}</p>
      </main>
    );
  }
  if (session === "problem") {
    return (
      <main className="narrow">
        <p role="alert">{text.serverProblem}</p>
        <button type="button" onClick={load}>
          {text.tryAgain}
        </button>
      </main>
    );
  }
  if (session.needs_setup) return <SetupPage onLoggedIn={logIn} />;
  if (!session.account) return <LoginPage onLoggedIn={logIn} />;
  if (session.account.must_choose_password)
    return (
      <ChoosePasswordPage
        account={session.account}
        onChosen={logIn}
        onLoggedOut={logOut}
      />
    );

  const isOwner = session.account.role === "owner";
  const layout = <Layout account={session.account} onLoggedOut={logOut} />;
  return (
    <Messages>
      <BrowserRouter>
        <Routes>
          <Route element={layout}>
            {/* One page for both, so that the list and uploads go on behind an open photo. */}
            <Route element={<PhotosPage onLoggedOut={logOut} />}>
              <Route index element={null} />
              <Route path="photos/:photoId" element={null} />
            </Route>
            <Route path="search" element={<SearchPage onLoggedOut={logOut} />}>
              <Route index element={null} />
              <Route path="photos/:photoId" element={null} />
            </Route>
            <Route
              path="location"
              element={<LocationPage onLoggedOut={logOut} />}
            >
              <Route index element={null} />
              <Route path="photos/:photoId" element={null} />
            </Route>
            <Route
              path="search/face/:faceId"
              element={<SimilarFacesPage onLoggedOut={logOut} />}
            >
              <Route index element={null} />
              <Route path="photos/:photoId" element={null} />
            </Route>
            <Route
              path="search/example"
              element={<ExamplePage onLoggedOut={logOut} />}
            >
              <Route index element={null} />
              <Route path="photos/:photoId" element={null} />
            </Route>
            <Route
              path="folder"
              element={
                isOwner ? (
                  <FolderPage onLoggedOut={logOut} />
                ) : (
                  <OnlyOwnerPage title={text.folder} />
                )
              }
            />
            <Route
              path="accounts"
              element={
                isOwner ? (
                  <AccountsPage onLoggedOut={logOut} />
                ) : (
                  <OnlyOwnerPage title={text.accounts} />
                )
              }
            />
            <Route
              path="people"
              element={<PeoplePage onLoggedOut={logOut} />}
            />
            <Route
              path="people/:id"
              element={<PersonPage isOwner={isOwner} onLoggedOut={logOut} />}
            />
            <Route
              path="questions"
              element={<QuestionsPage onLoggedOut={logOut} />}
            />
            <Route path="*" element={<NotFoundPage />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </Messages>
  );
}
