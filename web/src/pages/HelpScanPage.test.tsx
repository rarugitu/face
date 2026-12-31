import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type { HelperList } from "../api";
import { Messages } from "../parts/Messages";
import { text } from "../text/en";
import { HelpScanPage } from "./HelpScanPage";

const onLoggedOut = vi.fn();
let list: HelperList;
let changes: string[];
/** Refuses every change with this status. */
let refuse: number | undefined;

const one = {
  id: 3,
  started_at: "2026-12-31T10:00:00Z",
  expires_at: "2027-01-01T10:00:00Z",
};

beforeEach(() => {
  vi.resetAllMocks();
  list = { helpers: [], may_allow: true };
  changes = [];
  refuse = undefined;
  vi.stubGlobal(
    "fetch",
    vi.fn((address: string, options?: RequestInit) => {
      const method = options?.method;
      if (!method) return Promise.resolve(Response.json(list));
      const body = typeof options.body === "string" ? options.body : "";
      changes.push(`${method} ${address} ${body}`.trim());
      if (refuse)
        return Promise.resolve(new Response(null, { status: refuse }));
      list = { ...list, helpers: method === "DELETE" ? [] : [one] };
      return Promise.resolve(new Response(null, { status: 204 }));
    }),
  );
});

async function open(iam: string | null = "iam.example.com") {
  render(
    <Messages>
      <HelpScanPage iam={iam} onLoggedOut={onLoggedOut} />
    </Messages>,
  );
  if (iam) await screen.findByText(text.noHelpers);
}

function allow(code: string) {
  fireEvent.change(screen.getByLabelText(text.helpCode), {
    target: { value: code },
  });
  fireEvent.click(screen.getByRole("button", { name: text.helpAllow }));
}

test("says what is allowed, and allows it with the typed code", async () => {
  await open();
  screen.getByText(text.helpScanWarning);
  allow("BCDF-GHJK");
  await screen.findByText(text.helpAllowed);
  expect(changes).toEqual(['POST /api/helpers {"code":"BCDF-GHJK"}']);
});

test("the code never comes from the address", async () => {
  window.history.replaceState(null, "", "/help-scan?code=BCDF-GHJK");
  await open();
  expect(screen.getByLabelText(text.helpCode)).toHaveValue("");
});

test.each([
  [404, text.helpCodeWrong],
  [500, text.serverProblem],
])("explains why a code was refused: %i", async (status, reason) => {
  await open();
  refuse = status;
  allow("BBBB-BBBB");
  expect(await screen.findByRole("alert")).toHaveTextContent(reason);
});

test("a login with the password has to log in again", async () => {
  list.may_allow = false;
  await open();
  screen.getByText(text.helpNeedsIam);
  expect(screen.queryByLabelText(text.helpCode)).toBeNull();
  expect(screen.getByRole("link", { name: text.loginWithIam })).toHaveAttribute(
    "href",
    "/api/login/iam?to=help-scan",
  );
});

test("without a login service it says so, and asks nothing", async () => {
  await open(null);
  screen.getByText(text.helpWithoutIam);
  expect(fetch).not.toHaveBeenCalled();
});

test("ends the help of a computer at once", async () => {
  await open();
  allow("BCDF-GHJK");
  const name = text.helperEndOf(one.started_at);
  fireEvent.click(
    await screen.findByRole("button", { name }, { timeout: 5000 }),
  );
  await screen.findByText(text.helperEnded);
  expect(changes.at(-1)).toBe("DELETE /api/helpers/3");
  const heading = await screen.findByRole("heading", { name: text.helpers(0) });
  await vi.waitFor(() => {
    expect(heading).toHaveFocus();
  });
});

test("returns to the login when it has ended", async () => {
  await open();
  refuse = 401;
  allow("BCDF-GHJK");
  await vi.waitFor(() => {
    expect(onLoggedOut).toHaveBeenCalled();
  });
});
