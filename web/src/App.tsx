import { useEffect, useState } from "react";
import { text } from "./text/en";

type Server = "checking" | "reachable" | "problem";

const messages: Record<Server, string> = {
  checking: text.serverChecking,
  reachable: text.serverReachable,
  problem: text.serverProblem,
};

export function App() {
  const [server, setServer] = useState<Server>("checking");

  useEffect(() => {
    const leaving = new AbortController();
    fetch("/api/health", { signal: leaving.signal })
      .then((response) => {
        setServer(response.ok ? "reachable" : "problem");
      })
      .catch(() => {
        if (!leaving.signal.aborted) setServer("problem");
      });
    return () => {
      leaving.abort();
    };
  }, []);

  return (
    <main>
      <h1>{text.appName}</h1>
      <p role="status">{messages[server]}</p>
    </main>
  );
}
