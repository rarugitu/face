import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";
import { App } from "./App";
import { text } from "./text/en";

function serverAnswers(answer: () => Promise<Response>) {
  vi.stubGlobal("fetch", vi.fn(answer));
}

test("says when the server is reachable", async () => {
  serverAnswers(() => Promise.resolve(Response.json({ status: "ok" })));
  render(<App />);
  expect(await screen.findByText(text.serverReachable)).toBeInTheDocument();
});

test("says when the server has a problem", async () => {
  serverAnswers(() => Promise.resolve(new Response(null, { status: 503 })));
  render(<App />);
  expect(await screen.findByText(text.serverProblem)).toBeInTheDocument();
});

test("says when the server cannot be reached", async () => {
  serverAnswers(() => Promise.reject(new TypeError("Failed to fetch")));
  render(<App />);
  expect(await screen.findByText(text.serverProblem)).toBeInTheDocument();
});
