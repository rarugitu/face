import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router";
import { type Account, getSession, type SessionState } from "./api";
import { AccountsPage } from "./pages/AccountsPage";
import { ExamplePage } from "./pages/ExamplePage";
import { FolderPage } from "./pages/FolderPage";
import { HelpScanPage } from "./pages/HelpScanPage";
import { LocationPage } from "./pages/LocationPage";
import { LoginPage } from "./pages/LoginPage";
import { LookalikeGroupPage } from "./pages/LookalikeGroupPage";
import { LookalikeReportPage } from "./pages/LookalikeReportPage";
import { LookalikesPage } from "./pages/LookalikesPage";
import { NotFoundPage } from "./pages/NotFoundPage";
import { OnlyOwnerPage } from "./pages/OnlyOwnerPage";
import { PeoplePage } from "./pages/PeoplePage";
import { PersonPage } from "./pages/PersonPage";
import { PhotosPage } from "./pages/PhotosPage";
import { QuestionsPage } from "./pages/QuestionsPage";
import { SearchPage } from "./pages/SearchPage";
import { SetupPage } from "./pages/SetupPage";
import { SimilarFacesPage } from "./pages/SimilarFacesPage";
import { StoragePage } from "./pages/StoragePage";
import { TimeTravelPage } from "./pages/TimeTravelPage";
import { Layout } from "./parts/Layout";
import { MayChange } from "./parts/mayChange";
import { Messages } from "./parts/Messages";
import { useLanguage } from "./parts/useLanguage";
import { text } from "./text";

export function App() {
  // Draws every page again when the language changes, and keeps what someone is doing there.
  useLanguage();
  const [session, setSession] = useState<SessionState | "loading" | "problem">(
    "loading",
  );

  const load = useCallback(() => {
    getSession().then(setSession, () => {
      setSession("problem");
    });
  }, []);
  useEffect(load, [load]);

  const change = useCallback((news: Partial<SessionState>) => {
    setSession((before) =>
      typeof before === "string" ? before : { ...before, ...news },
    );
  }, []);

  function logIn(account: Account) {
    change({ needs_setup: false, account });
  }

  function logOut() {
    setSession((before) => {
      if (typeof before === "string") return before;
      // Visitors only get here when the owner does not let them look any more.
      const visitors_may_look = !!before.account && before.visitors_may_look;
      return { ...before, account: null, visitors_may_look };
    });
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
  const login = <LoginPage session={session} onLoggedIn={logIn} />;
  const { account } = session;
  if (!account && !session.visitors_may_look) return login;

  const isOwner = account?.role === "owner";
  const layout = <Layout account={account} onLoggedOut={logOut} />;
  return (
    <MayChange value={!!account}>
      <Messages>
        <BrowserRouter>
          <Routes>
            <Route
              path="login"
              element={account ? <Navigate to="/" replace /> : login}
            />
            {!account && <Route path="help-scan" element={login} />}
            <Route element={layout}>
              {/* One page for both, so that the list and uploads go on behind an open photo. */}
              <Route element={<PhotosPage onLoggedOut={logOut} />}>
                <Route index element={null} />
                <Route path="photos/:photoId" element={null} />
              </Route>
              <Route
                path="search"
                element={<SearchPage onLoggedOut={logOut} />}
              >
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
                path="storage"
                element={
                  isOwner ? (
                    <StoragePage onLoggedOut={logOut} />
                  ) : (
                    <OnlyOwnerPage title={text.storage} />
                  )
                }
              />
              <Route
                path="accounts"
                element={
                  isOwner ? (
                    <AccountsPage
                      session={session}
                      onVisitors={(visitors_may_look) => {
                        change({ visitors_may_look });
                      }}
                      onLoggedOut={logOut}
                    />
                  ) : (
                    <OnlyOwnerPage title={text.accounts} />
                  )
                }
              />
              <Route
                path="help-scan"
                element={
                  isOwner ? (
                    <HelpScanPage iam={session.iam} onLoggedOut={logOut} />
                  ) : (
                    <OnlyOwnerPage title={text.helpScan} />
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
                path="people/:id/time"
                element={<TimeTravelPage onLoggedOut={logOut} />}
              >
                <Route index element={null} />
                <Route path="photos/:photoId" element={null} />
              </Route>
              <Route
                path="similar"
                element={
                  account ? (
                    <LookalikesPage onLoggedOut={logOut} />
                  ) : (
                    <OnlyOwnerPage title={text.lookalikes.title} />
                  )
                }
              />
              <Route
                path="similar/report"
                element={
                  account ? (
                    <LookalikeReportPage onLoggedOut={logOut} />
                  ) : (
                    <OnlyOwnerPage title={text.lookalikes.reportTitle} />
                  )
                }
              />
              <Route
                path="similar/:photoId"
                element={
                  account ? (
                    <LookalikeGroupPage onLoggedOut={logOut} />
                  ) : (
                    <OnlyOwnerPage title={text.lookalikes.groupTitle} />
                  )
                }
              >
                <Route index element={null} />
                <Route path="photos/:openId" element={null} />
              </Route>
              <Route
                path="questions"
                element={
                  account ? (
                    <QuestionsPage onLoggedOut={logOut} />
                  ) : (
                    <OnlyOwnerPage title={text.questions} />
                  )
                }
              />
              <Route path="*" element={<NotFoundPage />} />
            </Route>
          </Routes>
        </BrowserRouter>
      </Messages>
    </MayChange>
  );
}
