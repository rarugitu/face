import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import { LICENCES } from "../licences";
import { App } from "./App";
import { text } from "./text/en";

const owner = { name: "Owner", role: "owner", must_choose_password: false };
const eve = { name: "Eve", role: "family", must_choose_password: false };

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

function session(needs_setup: boolean, account: typeof owner | null) {
  return () => Response.json({ needs_setup, account });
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

test("whoever has a first password chooses another one before anything else", async () => {
  window.history.replaceState(null, "", "/people");
  let status = 409;
  serverAnswers({
    "/api/session": session(false, { ...eve, must_choose_password: true }),
    "/api/password": () => new Response(null, { status }),
  });
  render(<App />);
  const title = { name: text.choosePasswordTitle };
  expect(await screen.findByRole("heading", title)).toHaveFocus();
  expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  fill(text.newPassword, "the first password");
  fill(text.repeatPassword, "the first password");
  const save = screen.getByRole("button", { name: text.choosePassword });
  fireEvent.click(save);
  expect(await screen.findByRole("alert")).toHaveTextContent(
    text.stillFirstPassword,
  );
  status = 204;
  fireEvent.click(save);
  await screen.findByRole("heading", { name: text.people });
  expect(fetch).toHaveBeenCalledWith(
    "/api/password",
    expect.objectContaining({
      body: JSON.stringify({ new: "the first password" }),
    }),
  );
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
