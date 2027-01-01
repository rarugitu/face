import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import "./style.css";

const root = document.getElementById("root");
if (!root) throw new Error("The page has no root element");

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);

// Shows a page of its own when there is no connection. Browsers allow that only over HTTPS and on
// the computer itself, and Face works the same without it.
if (import.meta.env.PROD && "serviceWorker" in navigator)
  navigator.serviceWorker.register("/no-connection.js").catch(() => undefined);
