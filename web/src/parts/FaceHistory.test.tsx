import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type { FaceHistory as History, HistoryAction } from "../api";
import { text } from "../text/en";
import { FaceHistory } from "./FaceHistory";

const anna = { id: 7, name: "Anna" };
const tom = { id: 8, name: "Tom" };
const nobody = { id: 9, name: null };
const at = "2027-01-03T14:05:00Z";

const action = (options: Partial<HistoryAction>): HistoryAction => ({
  by: "Eve",
  by_you: false,
  at,
  said: [{ answer_id: 1, person: anna, answer: "yes" }],
  undone: null,
  counts: true,
  may_undo: true,
  ...options,
});

const moved = action({
  by: "Owner",
  by_you: true,
  said: [
    { answer_id: 3, person: tom, answer: "yes" },
    { answer_id: 2, person: anna, answer: "no" },
  ],
});

let history: History | number;
const onChange = vi.fn();
const server = vi.fn<(address: string, options?: RequestInit) => unknown>(() =>
  Promise.resolve(
    typeof history === "number"
      ? new Response(null, { status: history })
      : Response.json(history),
  ),
);

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubGlobal("fetch", server);
});

function open() {
  render(<FaceHistory face={5} onChange={onChange} />);
  fireEvent.click(screen.getByRole("button", { name: text.faceHistory }));
}

test("says who said what, in one sentence for each action", async () => {
  history = {
    person: tom,
    confirmed: true,
    actions: [
      moved,
      action({ counts: false }),
      action({
        by: null,
        said: [{ answer_id: 0, person: nobody, answer: "no" }],
        undone: { by: null, by_you: false, at },
        counts: false,
        may_undo: false,
      }),
    ],
  };
  open();
  await screen.findByText(text.faceIsNow(tom, true));
  const items = screen.getAllByRole("listitem");
  expect(items[0]).toHaveTextContent(
    "You said that this is Tom, and not Anna.",
  );
  expect(items[1]).toHaveTextContent("Eve said that this is Anna.");
  expect(items[1]).toHaveTextContent(text.newerCounts);
  expect(items[2]).toHaveTextContent(
    "Someone whose account was removed said that this is not someone without a name.",
  );
  expect(items[2]).toHaveTextContent(
    "Undone by someone whose account was removed",
  );
  expect(items[2] && within(items[2]).queryByRole("button")).toBeNull();
  expect(screen.queryByText(text.undoOnlyOwn)).not.toBeInTheDocument();
});

test("undoes a whole action, and shows what is true now", async () => {
  history = { person: tom, confirmed: true, actions: [moved, action({})] };
  open();
  const undo = await screen.findByRole("button", {
    name: text.undoWhat("You said that this is Tom, and not Anna."),
  });
  const undone = { by: "Owner", by_you: true, at };
  history = {
    person: anna,
    confirmed: true,
    actions: [{ ...moved, undone, counts: false, may_undo: false }, action({})],
  };
  fireEvent.click(undo);
  fireEvent.click(undo);
  const now = await screen.findByText(text.faceIsNow(anna, true));
  expect(now).toHaveFocus();
  expect(screen.getByText(/^Undone by you/)).toBeInTheDocument();
  expect(onChange).toHaveBeenCalledTimes(1);
  expect(server).toHaveBeenCalledTimes(2);
  expect(server).toHaveBeenLastCalledWith(
    "/api/faces/5/history/undo",
    expect.objectContaining({ body: JSON.stringify({ answers: [3, 2] }) }),
  );
});

test("explains why the answers of others have no button", async () => {
  history = {
    person: anna,
    confirmed: true,
    actions: [action({ may_undo: false })],
  };
  open();
  await screen.findByText(text.undoOnlyOwn);
  expect(screen.queryByRole("button", { name: /^Undo/ })).toBeNull();
});

test("says when nobody has said anything", async () => {
  history = { person: anna, confirmed: false, actions: [] };
  open();
  await screen.findByText(text.noHistory);
  screen.getByText(text.faceIsNow(anna, false));
});

test.each([
  [404, text.historyGone, 1],
  [500, text.serverProblem, 0],
])("explains problems (%i)", async (status, explanation, looksAgain) => {
  history = { person: anna, confirmed: true, actions: [action({})] };
  open();
  const undo = await screen.findByRole("button", { name: /^Undo/ });
  history = status;
  fireEvent.click(undo);
  expect(await screen.findByRole("alert")).toHaveTextContent(explanation);
  expect(onChange).toHaveBeenCalledTimes(looksAgain);
  expect(undo).toBeInTheDocument();
});
