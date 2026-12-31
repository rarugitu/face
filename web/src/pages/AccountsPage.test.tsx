import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { MemoryRouter } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import type { ListedAccount } from "../api";
import { Messages } from "../parts/Messages";
import { text } from "../text/en";
import { AccountsPage } from "./AccountsPage";

const onLoggedOut = vi.fn();
let accounts: ListedAccount[];
let changes: string[];
/** Refuses every change with this status. */
let refuse: number | undefined;

beforeEach(() => {
  vi.resetAllMocks();
  accounts = [
    { id: 1, name: "Owner", role: "owner" },
    { id: 2, name: "Eve <b>", role: "family" },
  ];
  changes = [];
  refuse = undefined;
});

/** The page, with what the app remembers around it. */
function Accounts(props: { iam: string | null }) {
  const [mayLook, setMayLook] = useState(false);
  const account = { name: "Owner", role: "owner" as const };
  return (
    <AccountsPage
      session={{
        ...{ needs_setup: false, account, iam: props.iam },
        visitors_may_look: mayLook,
      }}
      onVisitors={setMayLook}
      onLoggedOut={onLoggedOut}
    />
  );
}

async function open({ iam = "iam.example.com" }: { iam?: string | null } = {}) {
  vi.stubGlobal(
    "fetch",
    vi.fn((address: string, options?: RequestInit) => {
      const method = options?.method;
      if (!method) return Promise.resolve(Response.json({ accounts }));
      const body = typeof options.body === "string" ? options.body : "";
      changes.push(`${method} ${address} ${body}`.trim());
      if (refuse)
        return Promise.resolve(new Response(null, { status: refuse }));
      if (method === "DELETE") accounts = accounts.slice(0, 1);
      return Promise.resolve(new Response("{}"));
    }),
  );
  render(
    <MemoryRouter>
      <Messages>
        <Accounts iam={iam} />
      </Messages>
    </MemoryRouter>,
  );
  await screen.findByText("Owner", { selector: ".path" });
}

const button = (name: string) => screen.getByRole("button", { name });

test("explains how someone new gets an account", async () => {
  await open();
  for (const step of text.addAccountSteps("iam.example.com"))
    screen.getByText(step);
});

test("says when no login service is set up", async () => {
  await open({ iam: null });
  screen.getByText(text.noIam);
});

test("lets visitors look, and keeps them out again", async () => {
  await open();
  const box = screen.getByRole("checkbox", { name: text.visitorsMayLook });
  expect(box).not.toBeChecked();
  expect(box).toHaveAccessibleDescription(
    `${text.visitorsExplanation} ${text.visitorsWarning}`,
  );
  fireEvent.click(box);
  await screen.findByText(text.visitorsLetIn);
  expect(box).toBeChecked();
  fireEvent.click(box);
  await screen.findByText(text.visitorsKeptOut);
  expect(box).not.toBeChecked();
  expect(changes).toEqual([
    'PUT /api/visitors {"may_look":true}',
    'PUT /api/visitors {"may_look":false}',
  ]);
});

test("the box stays as it was when that did not work", async () => {
  await open();
  refuse = 500;
  const box = screen.getByRole("checkbox", { name: text.visitorsMayLook });
  fireEvent.click(box);
  await screen.findByText(text.serverProblem);
  expect(box).not.toBeChecked();
});

test("removes an account only after explaining what stays", async () => {
  await open();
  fireEvent.click(button(text.removeAccountOf("Eve <b>")));
  const dialog = within(screen.getByRole("dialog"));
  for (const part of text.removeAccountExplanation("Eve <b>"))
    dialog.getByText(part);
  expect(changes).toEqual([]);
  fireEvent.click(dialog.getByRole("button", { name: text.removeAccount }));
  const list = await screen.findByRole("heading", {
    name: text.accountList(1),
  });
  await vi.waitFor(() => {
    expect(list).toHaveFocus();
  });
  expect(changes).toEqual(["DELETE /api/accounts/2"]);
});

test("the owner account cannot be removed here", async () => {
  await open();
  const owner = screen
    .getAllByRole("listitem")
    .find((item) => within(item).queryByText("Owner", { selector: ".path" }));
  expect(owner && within(owner).queryByRole("button")).toBeNull();
});

test("returns to the login when it has ended", async () => {
  await open();
  refuse = 401;
  fireEvent.click(button(text.removeAccountOf("Eve <b>")));
  fireEvent.click(
    within(screen.getByRole("dialog")).getByRole("button", {
      name: text.removeAccount,
    }),
  );
  await vi.waitFor(() => {
    expect(onLoggedOut).toHaveBeenCalled();
  });
});
