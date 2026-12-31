import { fireEvent, render, screen, within } from "@testing-library/react";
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
    { id: 1, name: "Owner", role: "owner", must_choose_password: false },
    { id: 2, name: "Eve <b>", role: "family", must_choose_password: false },
  ];
  changes = [];
  refuse = undefined;
});

async function open() {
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
      else if (address === "/api/accounts")
        accounts.push({
          id: 3,
          name: (JSON.parse(body) as { name: string }).name,
          role: "family",
          must_choose_password: true,
        });
      return Promise.resolve(new Response("{}"));
    }),
  );
  render(
    <Messages>
      <AccountsPage onLoggedOut={onLoggedOut} />
    </Messages>,
  );
  await screen.findByText("Owner", { selector: ".path" });
}

const button = (name: string) => screen.getByRole("button", { name });
const fill = (field: HTMLElement, value: string) =>
  fireEvent.change(field, { target: { value } });

test("creates an account and empties the form for the next one", async () => {
  await open();
  fill(screen.getByLabelText(text.name), " Tom ");
  fill(screen.getByLabelText(text.firstPassword), "a first password");
  fireEvent.click(button(text.createAccount));
  await screen.findByText(text.accountCreated("Tom"));
  await screen.findByText(text.accountStates.new);
  expect(changes).toEqual([
    'POST /api/accounts {"name":"Tom","password":"a first password"}',
  ]);
  expect(screen.getByLabelText(text.name)).toHaveValue("");
  expect(screen.getByLabelText(text.firstPassword)).toHaveValue("");
});

test("keeps the form when the name is taken", async () => {
  await open();
  refuse = 409;
  fill(screen.getByLabelText(text.name), "eve");
  fill(screen.getByLabelText(text.firstPassword), "a first password");
  fireEvent.click(button(text.createAccount));
  expect(await screen.findByRole("alert")).toHaveTextContent(
    text.accountNameTaken,
  );
  expect(screen.getByLabelText(text.name)).toHaveValue("eve");
});

test("resets a password", async () => {
  await open();
  fireEvent.click(button(text.resetPasswordOf("Eve <b>")));
  const dialog = within(screen.getByRole("dialog"));
  dialog.getByText(text.resetExplanation("Eve <b>"));
  fill(dialog.getByLabelText(text.firstPassword), "another password");
  fireEvent.click(dialog.getByRole("button", { name: text.resetPassword }));
  await screen.findByText(text.passwordWasReset("Eve <b>"));
  expect(changes).toEqual([
    'POST /api/accounts/2/password {"password":"another password"}',
  ]);
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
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

test("the owner account can be neither reset nor removed here", async () => {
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
