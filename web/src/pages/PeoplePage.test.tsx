import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { FakePeople } from "../test-people";
import { text } from "../text";

let server: FakePeople;
beforeEach(() => {
  server = new FakePeople();
});
afterEach(() => {
  vi.useRealTimers();
});

const field = (group: number) =>
  screen.getByRole<HTMLInputElement>("combobox", {
    name: text.whoIsGroup(group),
  });
const button = (name: string) => screen.getByRole("button", { name });
/** Someone who just got a name is on the page twice: in the list, and where the group was. */
const link = async (name: string, photos: number) =>
  (
    await screen.findAllByRole("link", {
      name: `${name} ${text.photoCount(photos)}`,
    })
  )[0];

async function open() {
  render(<App />);
  await screen.findByRole("heading", { level: 1, name: text.people });
}

async function openGroups() {
  await open();
  await screen.findByRole("combobox", { name: text.whoIsGroup(1) });
}

function type(group: number, name: string) {
  act(() => {
    field(group).focus();
  });
  fireEvent.change(field(group), { target: { value: name } });
}

/** The test environment does not send a form by itself when someone presses Enter. */
function press(key: string) {
  const element = document.activeElement ?? document.body;
  const goesOn = fireEvent.keyDown(element, { key });
  const form = element.closest("form");
  if (key === "Enter" && goesOn && form) fireEvent.submit(form);
}

test("P1: shows named people first, then groups with the largest first", async () => {
  server.add(1, "Tom");
  server.add(2, "Anna", 1);
  server.add(3, null, 2);
  server.add(4, null, 5);
  await openGroups();
  const links = within(screen.getByRole("main")).getAllByRole("link");
  expect(links.map((one) => one.getAttribute("href"))).toEqual(
    [2, 1, 4, 3].map((id) => `/people/${String(id)}`),
  );
  expect(links[0]).toHaveTextContent(`Anna ${text.photoCount(1)}`);
});

const finder = () => screen.getByRole("searchbox", { name: text.findPerson });
const peopleShown = () =>
  within(screen.getByRole("main"))
    .queryAllByRole("link")
    .map((one) => one.getAttribute("href"));
const find = (typed: string) =>
  fireEvent.change(finder(), { target: { value: typed } });

test("P10: finds people by a part of the name", async () => {
  server.add(1, "Łucja Nowak");
  server.add(2, "Tom");
  server.add(3, "Anna Nowak");
  server.add(4, null);
  await openGroups();
  find("NOWAK");
  expect(peopleShown()).toEqual(["/people/3", "/people/1", "/people/4"]);
  screen.getByText(text.peopleFound(2));
  fireEvent.keyDown(finder(), { key: "Enter" }); // two are left
  find("luc");
  expect(peopleShown()).toEqual(["/people/1", "/people/4"]);
  expect(window.location.href).not.toContain("luc");
  find("nobody");
  expect(peopleShown()).toEqual(["/people/4"]);
  screen.getByText(text.peopleFound(0));
  find("");
  expect(peopleShown()).toHaveLength(4);
});

test("P10: Enter opens the only one left, and going back keeps the text", async () => {
  server.add(1, "Anna");
  server.add(2, "Tom");
  await open();
  await link("Anna", 2);
  find("to");
  fireEvent.keyDown(finder(), { key: "Enter" });
  await screen.findByRole("heading", { level: 1, name: "Tom" });
  act(() => {
    window.history.back();
  });
  await link("Tom", 2);
  expect(finder()).toHaveValue("to");
  expect(peopleShown()).toEqual(["/people/2"]);
});

test("P10: one person alone needs no search", async () => {
  server.add(1, "Anna");
  await open();
  await link("Anna", 2);
  expect(screen.queryByRole("searchbox")).not.toBeInTheDocument();
});

test("P1: names one group after another with only the keyboard", async () => {
  server.add(1, null, 5);
  server.add(2, null, 4);
  await openGroups();
  type(1, "Anna");
  press("Enter");
  await vi.waitFor(() => {
    expect(field(2)).toHaveFocus();
  });
  type(2, "Tom");
  press("Enter");
  expect(await link("Tom", 4)).toBeInTheDocument();
  await vi.waitFor(() => {
    expect(button(text.updateList)).toHaveFocus();
  });
  expect(server.find(1)?.name).toBe("Anna");
  expect(server.find(2)?.name).toBe("Tom");
});

test("P2: offers known people while typing, and asks before merging", async () => {
  server.add(1, "Łucja Nowak", 3);
  server.add(2, "Tom", 3);
  server.add(3, null, 2);
  server.add(4, null, 1);
  await openGroups();
  type(1, "lu");
  expect(field(1)).toHaveAttribute("aria-expanded", "true");
  const option = screen.getByRole("option", { name: /Łucja Nowak/ });
  press("ArrowDown");
  expect(option).toHaveAttribute("aria-selected", "true");
  expect(field(1)).toHaveAttribute("aria-activedescendant", option.id);
  press("Enter");
  const dialog = within(screen.getByRole("dialog"));
  expect(server.changes).toEqual([]);
  fireEvent.click(dialog.getByRole("button", { name: text.samePerson }));
  await vi.waitFor(() => {
    expect(server.changes).toEqual([
      { method: "POST", address: "/api/people/1/merge", body: { others: [3] } },
    ]);
  });
  await vi.waitFor(() => {
    expect(field(2)).toHaveFocus();
  });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

test("Escape closes the suggestions, and the typed name counts", async () => {
  server.add(1, "Anna");
  server.add(2, null);
  await openGroups();
  type(1, "An");
  press("ArrowDown");
  press("Escape");
  expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  press("Enter");
  await vi.waitFor(() => {
    expect(server.find(2)?.name).toBe("An");
  });
});

test("a name that is taken can also belong to someone else", async () => {
  server.add(1, "Anna", 3);
  server.add(2, "anna", 1, true);
  server.add(3, null);
  await openGroups();
  type(1, "ANNA");
  press("Enter");
  const dialog = within(await screen.findByRole("dialog"));
  for (const photos of [3, 1])
    dialog.getByRole("button", {
      name: text.samePersonWith(text.photoCount(photos)),
    });
  expect(dialog.getByText(new RegExp(text.isHidden))).toBeInTheDocument();
  fireEvent.click(
    dialog.getByRole("button", { name: text.otherPerson("ANNA") }),
  );
  await vi.waitFor(() => {
    expect(server.changes.at(-1)?.body).toEqual({
      name: "ANNA",
      same_name: true,
    });
  });
  expect(await link("ANNA", 2)).toBeInTheDocument();
});

test("P8: hides several groups at once, and shows them again", async () => {
  for (const id of [1, 2, 3]) server.add(id, null, 9 - id);
  await openGroups();
  fireEvent.click(button(text.chooseAll));
  fireEvent.click(screen.getByLabelText(text.chooseGroup(2)));
  fireEvent.click(button(text.hideChosen(2)));
  await screen.findByText(text.groupsHidden(2));
  expect(server.changes).toHaveLength(1);
  expect(server.changes[0]?.body).toEqual({ people: [1, 3], hidden: true });
  // Group 2 did not move, and hiding can be taken back at once.
  expect(field(2)).toBeInTheDocument();
  const showAgain = button(text.showAgainWho(text.groupNumber(1)));
  act(() => {
    showAgain.focus();
  });
  fireEvent.click(showAgain);
  await vi.waitFor(() => {
    expect(field(1)).toHaveFocus();
  });
  expect(server.find(1)?.hidden).toBe(false);
});

test("P8: shows hidden people on request", async () => {
  server.add(1, "Anna");
  server.add(2, "Tom", 2, true);
  await open();
  const summary = await screen.findByText(text.hiddenPeople(1));
  expect(screen.queryByText("Tom")).not.toBeInTheDocument();
  const details = summary.closest("details");
  if (!details) throw new Error("no details");
  details.open = true;
  fireEvent(details, new Event("toggle"));
  await link("Tom", 2);
  fireEvent.click(button(text.showAgainWho("Tom")));
  await vi.waitFor(() => {
    expect(server.find(2)?.hidden).toBe(false);
  });
});

test("S5: new groups appear during a scan without moving the others", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  server.waiting = 5;
  server.add(1, null, 2);
  server.add(2, null, 1);
  await openGroups();
  type(1, "An");
  server.add(3, null, 9);
  server.people = server.people.filter((person) => person.id !== 2);
  await act(() => vi.advanceTimersByTimeAsync(2100));
  const srcs = () =>
    screen
      .getAllByRole("img", { name: /See the faces/ })
      .map((image) => image.getAttribute("src"));
  expect(srcs()).toEqual(["/api/faces/100/picture", "/api/faces/300/picture"]);
  expect(field(1)).toHaveValue("An");
  expect(field(1)).toHaveFocus();
  expect(field(3)).toBeInTheDocument();
  expect(screen.getByText(text.groupGone)).toBeInTheDocument();
  fireEvent.click(button(text.updateList));
  await vi.waitFor(() => {
    expect(srcs()).toEqual([
      "/api/faces/300/picture",
      "/api/faces/100/picture",
    ]);
  });
});

test("shows more groups on request", async () => {
  for (let id = 1; id <= 70; id++) server.add(id, null, 2);
  await openGroups();
  expect(screen.getAllByRole("combobox")).toHaveLength(60);
  fireEvent.click(button(text.moreGroups));
  await vi.waitFor(() => {
    expect(screen.getAllByRole("combobox")).toHaveLength(70);
  });
  expect(
    screen.queryByRole("button", { name: text.moreGroups }),
  ).not.toBeInTheDocument();
});

test("says so when a group has disappeared, and renews the list", async () => {
  server.add(1, null, 3);
  server.add(2, null, 2);
  await openGroups();
  server.people.shift();
  type(1, "Anna");
  press("Enter");
  await screen.findByText(text.changedMeanwhile);
  await vi.waitFor(() => {
    expect(screen.getAllByRole("combobox")).toHaveLength(1);
  });
  expect(server.find(2)?.name).toBeNull();
});

test("keeps the typed name when it could not be saved", async () => {
  server.add(1, null);
  await openGroups();
  server.refuse = 0;
  type(1, "Anna");
  press("Enter");
  await screen.findByText(text.serverProblem);
  expect(field(1)).toHaveValue("Anna");
  press("Enter");
  expect(await link("Anna", 2)).toBeInTheDocument();
});

test.each([
  [0, 0, text.peopleBeforePhotos],
  [5, 5, text.peopleDuringScan],
  [5, 0, text.noPeople],
])(
  "explains why there is nobody yet: %i photos, %i waiting",
  async (photos, waiting, explanation) => {
    server.photos = photos;
    server.waiting = waiting;
    await open();
    expect(await screen.findByText(explanation)).toBeInTheDocument();
  },
);

test("U10: visitors see everyone, but have nothing to change", async () => {
  server.isVisitor = true;
  server.add(1, "Tom");
  server.add(2, null, 3);
  server.add(3, "Anna", 2, true);
  await open();
  await link("Tom", 2);
  screen.getByRole("heading", { name: text.groupsForVisitors(1) });
  screen.getByRole("link", { name: text.facesOfGroup(1) });
  fireEvent.click(screen.getByText(text.hiddenPeople(1)));
  await link("Anna", 2);
  const main = within(screen.getByRole("main"));
  for (const role of ["button", "combobox", "checkbox"])
    expect(main.queryAllByRole(role)).toEqual([]);
});
