import {
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import { LICENCES } from "../licences";
import { App } from "./App";
import { text } from "./text/en";

const owner = { name: "Owner", role: "owner" };
const eve = { name: "Eve", role: "family" };

/** Answers each address with what the test gives, and fails for any other. */
function serverAnswers(answers: Record<string, () => Response>) {
  vi.stubGlobal(
    "fetch",
    vi.fn((address: string) => {
      const answer = answers[address];
      return answer
        ? Promise.resolve(answer())
        : Promise.reject(new TypeError("Failed to fetch"));
    }),
  );
}

function session(
  needs_setup: boolean,
  account: typeof owner | null,
  more: { iam?: string; visitors_may_look?: boolean } = {},
) {
  const others = { iam: null, visitors_may_look: false, ...more };
  return () => Response.json({ needs_setup, account, ...others });
}

function fill(label: string, value: string) {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
}

beforeEach(() => {
  window.history.replaceState(null, "", "/");
});

test("without an owner, it asks to make the owner account", async () => {
  serverAnswers({ "/api/session": session(true, null) });
  render(<App />);
  const title = await screen.findByRole("heading", { name: text.setupTitle });
  expect(title).toHaveFocus();
});

test("notices that the repeated password is different", async () => {
  serverAnswers({ "/api/session": session(true, null) });
  render(<App />);
  await screen.findByRole("heading", { name: text.setupTitle });
  fill(text.name, "Owner");
  fill(text.password, "a long password");
  fill(text.repeatPassword, "another password");
  fireEvent.click(screen.getByRole("button", { name: text.setupButton }));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    text.passwordsDiffer,
  );
  expect(fetch).toHaveBeenCalledTimes(1);
});

test("without a login, it shows only the login page", async () => {
  window.history.replaceState(null, "", "/people");
  serverAnswers({ "/api/session": session(false, null) });
  render(<App />);
  await screen.findByRole("heading", { name: text.loginTitle });
  expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
});

test.each([
  [new Response(null, { status: 401 }), text.loginRefused],
  [
    new Response(null, { status: 429, headers: { "Retry-After": "40" } }),
    text.tooManyAttempts(40),
  ],
  [new Response(null, { status: 500 }), text.serverProblem],
])("explains why logging in failed", async (answer, explanation) => {
  serverAnswers({
    "/api/session": session(false, null),
    "/api/login": () => answer,
  });
  render(<App />);
  await screen.findByRole("heading", { name: text.loginTitle });
  fill(text.name, "Owner");
  fill(text.password, "wrong");
  fireEvent.click(screen.getByRole("button", { name: text.loginButton }));
  expect(await screen.findByRole("alert")).toHaveTextContent(explanation);
});

test("opens the photos after logging in", async () => {
  serverAnswers({
    "/api/session": session(false, null),
    "/api/login": () => Response.json(owner),
  });
  render(<App />);
  await screen.findByRole("heading", { name: text.loginTitle });
  fill(text.name, "Owner");
  fill(text.password, "a long password");
  fireEvent.click(screen.getByRole("button", { name: text.loginButton }));
  expect(
    await screen.findByRole("heading", { name: text.photos }),
  ).toBeInTheDocument();
});

test("credits GeoNames, as its licence asks", async () => {
  serverAnswers({ "/api/session": session(false, owner) });
  render(<App />);
  const footer = within(await screen.findByRole("contentinfo"));
  expect(footer.getByRole("link", { name: text.geoNames })).toHaveAttribute(
    "href",
    "https://www.geonames.org/",
  );
  expect(
    footer.getByRole("link", { name: text.placeNamesLicence }),
  ).toHaveAttribute("href", "https://creativecommons.org/licenses/by/4.0/");
});

test("leads to the licences of the packages in it", async () => {
  serverAnswers({ "/api/session": session(false, owner) });
  render(<App />);
  const footer = within(await screen.findByRole("contentinfo"));
  expect(
    footer.getByRole("link", { name: text.softwareLicences }),
  ).toHaveAttribute("href", `/${LICENCES}`);
});

test("returns to the login page when the login has ended", async () => {
  window.history.replaceState(null, "", "/folder");
  serverAnswers({
    "/api/session": session(false, owner),
    "/api/logout": () => new Response(null, { status: 401 }),
  });
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: text.logOut }));
  await screen.findByRole("heading", { name: text.loginTitle });
  // Whoever logs in next does not start on the page of someone else.
  expect(window.location.pathname).toBe("/");
});

test("says when logging out did not work", async () => {
  serverAnswers({
    "/api/session": session(false, owner),
    "/api/scan": () => Response.json({ total: 0, waiting: 0, photos: 0 }),
    "/api/uploads": () => Response.json({ count: 0, uploads: [] }),
    "/api/photos": () => Response.json({ photos: [], has_older: false }),
  });
  render(<App />);
  fireEvent.click(await screen.findByRole("button", { name: text.logOut }));
  expect(await screen.findByText(text.serverProblem)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: text.close }));
  expect(screen.queryByText(text.serverProblem)).not.toBeInTheDocument();
});

test("can try again when the server cannot be reached", async () => {
  serverAnswers({});
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    text.serverProblem,
  );
  serverAnswers({ "/api/session": session(false, null) });
  fireEvent.click(screen.getByRole("button", { name: text.tryAgain }));
  await screen.findByRole("heading", { name: text.loginTitle });
});

test("the first choice is to log in with a passkey", async () => {
  serverAnswers({
    "/api/session": session(false, null, { iam: "iam.example.com" }),
  });
  render(<App />);
  const link = await screen.findByRole("link", { name: text.loginWithIam });
  expect(link).toHaveAttribute("href", "/api/login/iam");
  screen.getByText(text.iamExplanation("iam.example.com"));
  expect(screen.getByLabelText(text.password)).not.toBeVisible();
  expect(
    screen.queryByRole("link", { name: text.lookWithoutLogin }),
  ).not.toBeInTheDocument();
});

test.each([
  ["no_role", text.iamProblems.no_role],
  ["unavailable", text.iamProblems.unavailable],
  ["<b>anything</b>", text.iamProblems.failed],
])("explains the problem %s once", async (problem, explanation) => {
  const query = new URLSearchParams({ problem }).toString();
  window.history.replaceState(null, "", `/login?${query}`);
  serverAnswers({
    "/api/session": session(false, null, { iam: "iam.example.com" }),
  });
  render(<App />);
  expect(await screen.findByRole("alert")).toHaveTextContent(explanation ?? "");
  await waitFor(() => {
    expect(window.location.search).toBe("");
  });
});

const VISITORS = { iam: "iam.example.com", visitors_may_look: true };
const LIBRARY = {
  "/api/scan": () => Response.json({ total: 0, waiting: 0, photos: 0 }),
  "/api/photos": () => Response.json({ photos: [], has_older: false }),
};

test("visitors look around without a login", async () => {
  serverAnswers({ "/api/session": session(false, null, VISITORS), ...LIBRARY });
  render(<App />);
  await screen.findByText(text.noPhotosForVisitors);
  expect(screen.queryByLabelText(text.addPhotos)).not.toBeInTheDocument();
  for (const name of [text.people, text.search, text.location])
    screen.getByRole("link", { name });
  for (const name of [text.questions, text.folder, text.accounts])
    expect(screen.queryByRole("link", { name })).not.toBeInTheDocument();
  for (const name of [text.logOut, text.changePassword])
    expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  // Neither what others have uploaded, nor the number of questions.
  const asked = vi.mocked(fetch).mock.calls.map(([address]) => address);
  expect(new Set(asked)).toEqual(
    new Set(["/api/session", "/api/scan", "/api/photos"]),
  );
  fireEvent.click(screen.getByRole("link", { name: text.loginButton }));
  await screen.findByRole("heading", { name: text.loginTitle });
  expect(
    screen.getByRole("link", { name: text.lookWithoutLogin }),
  ).toHaveAttribute("href", "/");
});

test.each(["/questions", "/folder", "/accounts"])(
  "visitors have to log in for %s",
  async (address) => {
    window.history.replaceState(null, "", address);
    serverAnswers({ "/api/session": session(false, null, VISITORS) });
    render(<App />);
    await screen.findByText(text.needsLogin);
    expect(fetch).toHaveBeenCalledTimes(1);
  },
);

test("visitors have to log in once the owner does not let them look any more", async () => {
  const refused = () => new Response(null, { status: 401 });
  serverAnswers({
    "/api/session": session(false, null, VISITORS),
    "/api/scan": refused,
  });
  render(<App />);
  await screen.findByRole("heading", { name: text.loginTitle });
  expect(
    screen.queryByRole("link", { name: text.lookWithoutLogin }),
  ).not.toBeInTheDocument();
});

test("the login page leads whoever is logged in to the photos", async () => {
  window.history.replaceState(null, "", "/login");
  serverAnswers({ "/api/session": session(false, eve) });
  render(<App />);
  await screen.findByRole("heading", { name: text.photos });
  expect(window.location.pathname).toBe("/");
  expect(
    screen.queryByRole("button", { name: text.changePassword }),
  ).not.toBeInTheDocument();
});

test.each([
  ["/folder", text.folder],
  ["/accounts", text.accounts],
])("tells family members that %s is not for them", async (address, title) => {
  window.history.replaceState(null, "", address);
  serverAnswers({ "/api/session": session(false, eve) });
  render(<App />);
  await screen.findByRole("heading", { name: title });
  screen.getByText(text.onlyForOwner);
  expect(screen.queryByRole("link", { name: title })).not.toBeInTheDocument();
  expect(fetch).not.toHaveBeenCalledWith(`/api${address}`, expect.anything());
});

test("shows the owner the way to the accounts and the folder", async () => {
  serverAnswers({ "/api/session": session(false, owner) });
  render(<App />);
  await screen.findByRole("link", { name: text.accounts });
  screen.getByRole("link", { name: text.folder });
});

test("logging in for the page that allows a helper leads back there", async () => {
  const link = async (path: string) => {
    window.history.replaceState(null, "", path);
    serverAnswers({
      "/api/session": session(false, null, {
        iam: "iam.example.com",
        visitors_may_look: true,
      }),
    });
    const { unmount } = render(<App />);
    const found = await screen.findByRole("link", { name: text.loginWithIam });
    const address = found.getAttribute("href");
    unmount();
    return address;
  };
  expect(await link("/help-scan")).toBe("/api/login/iam?to=help-scan");
  expect(await link("/login")).toBe("/api/login/iam");
});
